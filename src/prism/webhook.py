from __future__ import annotations

import hashlib
import hmac
from typing import Protocol

REVIEW_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


class DeliveryStore(Protocol):
    async def first_seen(self, delivery_id: str) -> bool:
        """Atomically record the id; True only the first time (e.g. Redis SET NX EX)."""


def review_job(event_name: str | None, event: dict) -> dict | None:
    """Return the job to enqueue, or None if this event needs no review."""
    if event_name != "pull_request" or event.get("action") not in REVIEW_ACTIONS:
        return None
    pr = event["pull_request"]
    if pr.get("draft"):
        return None
    return {
        "installation_id": event["installation"]["id"],
        "repo": event["repository"]["full_name"],
        "number": pr["number"],
        "head_sha": pr["head"]["sha"],
    }
