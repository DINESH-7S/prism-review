from __future__ import annotations

from .models import Finding

MARKER_PREFIX = "<!-- prism:fp="
REVIEW_MARKER = "<!-- prism:review -->"


def comment_body(f: Finding) -> str:
    parts = [f"**{f.agent.capitalize() or 'PRism'}, {f.severity.value}** — {f.title}", "", f.explanation]
    if f.suggestion:
        parts += ["", "```suggestion", f.suggestion, "```"]
    parts += ["", f"{MARKER_PREFIX}{f.fingerprint} -->"]
    return "\n".join(parts)


def extract_fingerprints(body: str) -> set[str]:
    out: set[str] = set()
    start = 0
    while (i := body.find(MARKER_PREFIX, start)) != -1:
        j = body.find(" -->", i)
        if j == -1:
            break
        out.add(body[i + len(MARKER_PREFIX):j].strip())
        start = j
    return out


def summary(kept: list[Finding], _unused, notes: list[str]) -> str:
    head = f"PRism reviewed this change and found {len(kept)} issue(s)." if kept else "PRism found no issues to report."
    return "\n\n".join([head, *notes, REVIEW_MARKER])
