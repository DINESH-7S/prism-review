from __future__ import annotations

import asyncio
import logging

from .agents import Agent
from .aggregate import aggregate
from .config import RepoConfig, load_config
from .diff import chunk, to_file_diffs
from .github import GitHub
from .llm import BudgetExceeded
from .models import Finding, ReviewReport
from .redact import redact
from .render import summary

log = logging.getLogger("prism.pipeline")


async def review_pull_request(
    gh: GitHub, agents: list[Agent], repo: str, number: int, head_sha: str, *,
    cfg: RepoConfig | None = None, chunk_budget: int = 6000, hints: str = "",
    shadow: bool = False,
) -> ReviewReport:
    report = ReviewReport()
    pr = await gh.pull_request(repo, number)
    if pr["head"]["sha"] != head_sha:
        report.skipped_reason = "stale"
        log.info("stale job: a newer commit exists", extra={"repo": repo, "pr": number})
        return report
    if pr.get("draft"):
        report.skipped_reason = "draft"
        return report
    if await gh.already_reviewed(repo, number, head_sha):
        report.skipped_reason = "already-reviewed"
        return report

    if cfg is None:  # config comes from the default branch so a PR can't loosen its own review
        cfg = load_config(await gh.file_text(repo, ".prism.yml", pr["base"]["repo"]["default_branch"]))

    diffs = to_file_diffs(await gh.pull_files(repo, number), cfg.ignore)
    report.files_reviewed = len(diffs)
    if not diffs:
        report.skipped_reason = "no-reviewable-files"
        return report

    chunks: list[str] = []
    for c in chunk(diffs, chunk_budget):
        clean, n = redact(c)
        chunks.append(clean)
        report.redactions += n
    report.chunks = len(chunks)

    enabled = [a for a in agents if getattr(cfg, a.name).enabled]
    jobs = [(a, c) for a in enabled for c in chunks]
    results = await asyncio.gather(
        *(a.review(c, hints if a.name == "security" else "") for a, c in jobs),
        return_exceptions=True)

    findings: list[Finding] = []
    for (agent, _), res in zip(jobs, results):
        if isinstance(res, BaseException):
            kind = "budget" if isinstance(res, BudgetExceeded) else type(res).__name__
            report.agent_failures.append(f"{agent.name}:{kind}")
            continue
        found, _rejected = res
        floor = getattr(cfg, agent.name).min_confidence or 0
        findings.extend(f for f in found if f.confidence >= floor)

    stats = aggregate(findings, diffs, min_confidence=cfg.min_confidence,
                      max_comments=cfg.max_comments,
                      posted_fingerprints=await gh.posted_fingerprints(repo, number))
    report.stats = stats

    notes = []
    if report.agent_failures:
        notes.append("Partial review: " + ", ".join(sorted(set(report.agent_failures))))
    if stats.truncated:
        notes.append(f"{stats.truncated} lower-priority findings were not posted.")
    if (stats.kept or notes) and not shadow:
        await gh.publish_review(repo, number, head_sha, stats.kept, summary(stats.kept, None, notes))
        report.posted = True
    return report
