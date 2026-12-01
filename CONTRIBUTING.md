# Contributing

Contributions from the team and from outside are welcome.

## Setup
```bash
git clone https://github.com/DINESH-7S/prism-review && cd prism-review
pip install -e ".[dev]"
ruff check src tests && pytest -q
```

## Workflow
1. Pick or open an issue and say you're taking it.
2. Branch from `main`: `feat/<short-name>` or `fix/<short-name>`.
3. Keep the PR small and say which failure mode it fixes.
4. `ruff check src tests` and `pytest -q` must pass. Add or update tests with the change.
5. Open a PR. One review is required before merge. Squash-merge.

## Areas (pick one to own)
| Area | Covers |
|---|---|
| Pipeline | `pipeline.py`, `github.py`, `diff.py`, config |
| Agents | prompts, `agents.py`, `llm.py`, static-analysis hints |
| Quality | benchmark cases, ablations, CI quality gate, feedback loop |
| Reliability | Action packaging, `server/`, observability, security controls |

Benchmark cases (a PR diff with labelled planted defects) are the easiest first contribution.

## Rules PRs must not break
- Agents have no tools, and the review event is always `COMMENT`.
- Inline comments go only on added lines.
- Source code is never stored.
- Changes to `src/prism/prompts/`, `agents.py`, `aggregate.py` or the default model include benchmark numbers in the PR description (the benchmark is a roadmap item).

Commit messages: short, imperative, plain.
