from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    (
        "assignment",
        re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b(\s*[:=]\s*)(['\"])([^'\"]{8,})\3"),
    ),
]


def redact(text: str) -> tuple[str, int]:
    """Return (redacted_text, number_of_redactions). The security agent still sees
    that a secret was hard-coded, because the key name and quotes survive."""
    count = 0
    for name, pattern in _PATTERNS:
        if name == "assignment":
            text, n = pattern.subn(
                lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED]{m.group(3)}", text
            )
        else:
            text, n = pattern.subn(f"[REDACTED:{name}]", text)
        count += n
    return text, count
