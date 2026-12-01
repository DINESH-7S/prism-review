from __future__ import annotations

from .models import SEVERITY_RANK, AggregateStats, FileDiff, Finding


def aggregate(
    findings: list[Finding],
    diffs: list[FileDiff],
    *,
    min_confidence: float,
    max_comments: int,
    posted_fingerprints: frozenset[str] = frozenset(),
) -> AggregateStats:
    stats = AggregateStats(received=len(findings))
    added = {d.path: d.added_lines for d in diffs}
    best: dict[tuple[str, int, str], Finding] = {}
    for f in findings:
        if f.confidence < min_confidence:
            stats.low_confidence += 1
            continue
        if f.line not in added.get(f.file, frozenset()):
            stats.off_diff += 1  # the hallucination guard
            continue
        if f.fingerprint in posted_fingerprints:
            stats.already_posted += 1
            continue
        key = (f.file, f.line, f.category)
        prev = best.get(key)
        if prev is None:
            best[key] = f
            continue
        stats.duplicates += 1
        if (SEVERITY_RANK[f.severity], -f.confidence) < (SEVERITY_RANK[prev.severity], -prev.confidence):
            best[key] = f
    ranked = sorted(best.values(),
                    key=lambda f: (SEVERITY_RANK[f.severity], -f.confidence, f.file, f.line))
    stats.truncated = max(0, len(ranked) - max_comments)
    stats.kept = ranked[:max_comments]
    return stats
