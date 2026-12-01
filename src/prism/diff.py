from __future__ import annotations

import fnmatch
import re

from .models import DiffLine, FileDiff, Hunk

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

DEFAULT_IGNORE = [
    "*.lock", "package-lock.json", "*.min.js", "*.min.css", "*.map", "*_pb2.py",
    "dist/*", "vendor/*", "*/vendor/*", "*/dist/*",
]


def estimate_tokens(text: str) -> int:
    """Deliberately conservative: 4 characters per token."""
    return max(1, len(text) // 4)


def parse_patch(patch: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    new_ln = 0
    for raw in patch.splitlines():
        if m := HUNK_RE.match(raw):
            new_ln = int(m.group(1))
            hunks.append(Hunk())
            continue
        if not hunks or raw.startswith("\\"):  # preamble or "\ No newline at end of file"
            continue
        if raw.startswith("-"):
            continue  # deleted lines don't exist on the RIGHT side
        added = raw.startswith("+")
        hunks[-1].lines.append(DiffLine(new_ln, raw[1:], added))
        new_ln += 1
    return hunks


def is_ignored(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(path.rsplit("/", 1)[-1], g) for g in globs)


def to_file_diffs(files: list[dict], ignore: list[str]) -> list[FileDiff]:
    """Drop removed files, files with no patch (binary/oversized) and ignored globs."""
    out: list[FileDiff] = []
    for f in files:
        if f.get("status") == "removed" or not f.get("patch"):
            continue
        if is_ignored(f["filename"], ignore):
            continue
        hunks = parse_patch(f["patch"])
        if hunks:
            out.append(FileDiff(f["filename"], hunks))
    return out


def render_hunk(path: str, h: Hunk) -> str:
    rows = [f"### {path}"]
    for ln in h.lines:
        mark = "+" if ln.added else " "
        rows.append(f"{ln.number:>5} {mark} {ln.text}")
    return "\n".join(rows)


def chunk(diffs: list[FileDiff], budget_tokens: int) -> list[str]:
    """Pack hunks into chunks under the token budget. Splits at hunk boundaries.
    A single hunk larger than the budget is split by lines as a last resort."""
    pieces: list[str] = []
    for fd in diffs:
        for h in fd.hunks:
            text = render_hunk(fd.path, h)
            if estimate_tokens(text) <= budget_tokens:
                pieces.append(text)
                continue
            header, *rows = text.split("\n")
            buf: list[str] = []
            for row in rows:
                if buf and estimate_tokens("\n".join([header, *buf, row])) > budget_tokens:
                    pieces.append("\n".join([header, *buf]))
                    buf = []
                buf.append(row)
            if buf:
                pieces.append("\n".join([header, *buf]))
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for p in pieces:
        cost = estimate_tokens(p)
        if current and size + cost > budget_tokens:
            chunks.append("\n\n".join(current))
            current, size = [], 0
        current.append(p)
        size += cost
    if current:
        chunks.append("\n\n".join(current))
    return chunks
