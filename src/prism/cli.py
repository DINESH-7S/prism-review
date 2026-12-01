from __future__ import annotations

import argparse
import asyncio
import os
import sys

from .agents import build_agents
from .github import GitHub
from .llm import Gateway
from .pipeline import review_pull_request


async def _run(args: argparse.Namespace) -> int:
    gh = GitHub(args.token, bot_login=args.bot_login)
    gw = Gateway(models=args.model.split(","), token_budget=args.token_budget)
    try:
        rep = await review_pull_request(gh, build_agents(gw), args.repo, args.pr, args.sha,
                                        shadow=args.shadow)
    finally:
        await gh.aclose()
    print(f"files={rep.files_reviewed} chunks={rep.chunks} redactions={rep.redactions} "
          f"posted={rep.posted} skipped={rep.skipped_reason} failures={rep.agent_failures}")
    if rep.stats:
        s = rep.stats
        print(f"received={s.received} kept={len(s.kept)} low_conf={s.low_confidence} "
              f"off_diff={s.off_diff} dup={s.duplicates} already={s.already_posted} trunc={s.truncated}")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(prog="prism")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review", help="review one pull request")
    r.add_argument("--repo", required=True, help="owner/name")
    r.add_argument("--pr", type=int, required=True)
    r.add_argument("--sha", required=True, help="head commit SHA to review")
    r.add_argument("--model", default=os.environ.get("PRISM_MODEL", "groq/llama-3.3-70b-versatile"))
    r.add_argument("--token-budget", type=int, default=int(os.environ.get("PRISM_TOKEN_BUDGET", "200000")))
    r.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    r.add_argument("--bot-login", default=os.environ.get("PRISM_BOT_LOGIN", "github-actions[bot]"))
    r.add_argument("--shadow", action="store_true", help="run everything, post nothing")
    args = p.parse_args()
    if not args.token:
        sys.exit("GITHUB_TOKEN (or --token) is required")
    sys.exit(asyncio.run(_run(args)))
