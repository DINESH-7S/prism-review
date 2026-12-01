# Contributing

1. `pip install -e ".[dev]"`
2. `ruff check src tests && pytest -q` must pass before you open a PR.
3. Changes to `src/prism/prompts/`, `agents.py`, `aggregate.py` or the default model must
   include benchmark numbers in the PR description (the benchmark lands in Phase 1).
4. Keep PRs small and describe the failure mode they fix.

Design rules that PRs must not break: agents have no tools; the review event is always
`COMMENT`; inline comments only go on added lines; source code is never stored.
