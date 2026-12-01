# PRism

**Multi-agent code review for GitHub pull requests.**
Security and performance agents review the diff and post one review with only the findings they can place on a changed line.

[![CI](https://github.com/DINESH-7S/prism-review/actions/workflows/ci.yml/badge.svg)](https://github.com/DINESH-7S/prism-review/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat&logo=python&logoColor=white&labelColor=151B2E)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=flat&logo=pydantic&logoColor=white&labelColor=151B2E)
![httpx](https://img.shields.io/badge/httpx-async-0A7CFF?style=flat&labelColor=151B2E)
![LiteLLM](https://img.shields.io/badge/LiteLLM-multi--provider-4FD1B5?style=flat&labelColor=151B2E)
![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-ready-2088FF?style=flat&logo=githubactions&logoColor=white&labelColor=151B2E)
![pytest](https://img.shields.io/badge/tests-25_passing-0A9EDC?style=flat&logo=pytest&logoColor=white&labelColor=151B2E)
![License](https://img.shields.io/badge/license-MIT-F5C26B?style=flat&labelColor=151B2E)

> **Status: early.** The engine, GitHub client and tests exist. It has not yet been run against a real model, and there is no precision benchmark, so no quality claims are made.

PRism advises and never approves, blocks or edits code. The review event is always `COMMENT`, the agents have no tools, and the diff is treated as untrusted input.

## What a review looks like

```
app/routes/users.py                                   line 42
  Security, high — SQL injection via f-string query
  The name parameter is interpolated into SQL, so ' OR '1'='1 returns every user.
  Use a bound parameter.
```

## How it works

```mermaid
flowchart LR
    A[PR event] --> B[Fetch patches]
    B --> C[Filter + number lines]
    C --> D[Chunk to token budget]
    D --> E[Redact secrets]
    E --> F[Security agent]
    E --> G[Performance agent]
    F --> H[Aggregate]
    G --> H
    H --> I[Post one review]
```

1. Drop deleted, binary and ignored files (lockfiles, minified bundles, vendored code).
2. Number every diff line so the model copies line numbers instead of counting them.
3. Redact known key formats and secret assignments before any model call.
4. Run each enabled agent through one gateway that enforces a token budget, retries bad output and falls back across models.
5. Aggregate: drop low confidence, drop findings not on an added line, drop anything already posted, merge duplicates, rank, cap.
6. Post a single review. If GitHub rejects inline comments (422), post a summary-only review.

Idempotency lives in the PR itself. Every inline comment carries a hidden fingerprint that is read back only from the bot's own comments, and a head commit the bot already reviewed is skipped.

## Quick start

```bash
pip install -e ".[dev]"
pytest -q

export GITHUB_TOKEN=...  GROQ_API_KEY=...
prism review --repo owner/name --pr 1 --sha <head-sha> --shadow   # runs everything, posts nothing
```

Per-repository policy goes in `.prism.yml` on the default branch. Unknown keys are errors, so typos fail loudly.

```yaml
version: 1
min_confidence: 0.7
max_comments: 10
ignore: ["migrations/*", "docs/*"]
security: { min_confidence: 0.6 }
performance: { enabled: true }
```

## Project layout

| Path | Role |
|---|---|
| `src/prism/diff.py` | Patch parsing, filtering, budget-aware chunking |
| `src/prism/redact.py` | Secret redaction before model calls |
| `src/prism/llm.py` | Gateway: token budget, retries, model fallback |
| `src/prism/agents.py`, `prompts/` | Thin agents: versioned prompt + strict JSON contract |
| `src/prism/aggregate.py` | Quality filters, de-duplication, ranking |
| `src/prism/github.py` | Resilient client: pagination, rate limits, 422 fallback |
| `src/prism/pipeline.py` | The review run, shared by CLI, Action and App |
| `server/ingress.py` | Webhook ingress for a hosted App (stub) |

## Known limits

- GitHub Action mode cannot review fork PRs (read-only token, no secrets).
- Redaction is pattern-based defence in depth, not a guarantee, and code goes to the configured model provider. Use a self-hosted model for private code.
- The test-writer agent is not implemented.

## Roadmap

- [x] Core engine, GitHub client, 25 tests
- [ ] Labelled benchmark (50+ PRs) and ablation: one prompt vs specialist agents
- [ ] GitHub Action packaging and a CI quality gate
- [ ] Hosted GitHub App (webhook ingress, queue, workers)

## Contributing and security

Contributors are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, workflow and the areas you can own, and [SECURITY.md](SECURITY.md) to report vulnerabilities.

[![Contributors](https://contrib.rocks/image?repo=DINESH-7S/prism-review)](https://github.com/DINESH-7S/prism-review/graphs/contributors)

## License

MIT
