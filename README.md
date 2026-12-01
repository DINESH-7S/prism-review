# prism-review

A multi-agent code reviewer for GitHub pull requests. When a PR is opened or updated,
specialist agents (security, performance) review the diff, and PRism posts one review
containing only findings it can place on a changed line with high confidence.

It advises and never approves, blocks or edits code: the review event is hard-coded to
`COMMENT`, agents have no tools, and the diff is treated as untrusted input.

> **Status: early.** The core engine, GitHub client and tests exist. It has not yet been
> run against a real model, and there is no precision benchmark yet, so no quality claims
> are made. See the roadmap.

## How it works
1. Fetch the PR and its per-file patches; drop deleted, binary and ignored files.
2. Number every diff line, pack hunks into token-budgeted chunks, redact secrets.
3. Run each enabled agent over each chunk through one gateway (budget, retry, fallback).
4. Aggregate: drop low confidence, drop findings not on an added line, drop anything
   already posted, merge duplicates, rank, cap.
5. Post one review. If GitHub rejects inline comments (422), post a summary-only review.

Idempotency lives in the PR itself: every inline comment carries a hidden fingerprint,
read back only from the bot's own comments, and a review is skipped if the bot already
reviewed that head commit.

## Usage
```bash
pip install -e ".[dev]"
pytest -q

export GITHUB_TOKEN=...  GROQ_API_KEY=...
prism review --repo owner/name --pr 1 --sha <head-sha> --shadow   # runs, posts nothing
```
Per-repository policy goes in `.prism.yml` on the default branch (unknown keys are errors).

## Known limits
- GitHub Action mode cannot review fork PRs (read-only token, no secrets).
- Redaction is pattern-based defence in depth, not a guarantee; code goes to the configured
  model provider. Use a self-hosted model for private code.
- The test-writer agent is not implemented.

## Roadmap
- [x] Core engine, GitHub client, 25 tests
- [ ] Labelled benchmark (50+ PRs) and ablation: one prompt vs specialists
- [ ] GitHub Action packaging and CI quality gate
- [ ] Webhook ingress for a hosted GitHub App (`server/ingress.py` is a stub)

## License
MIT
