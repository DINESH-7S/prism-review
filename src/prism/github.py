from __future__ import annotations

import asyncio
import base64
import logging
import random

import httpx

from .models import Finding
from .render import REVIEW_MARKER, comment_body, extract_fingerprints

log = logging.getLogger("prism.github")

RETRYABLE = {500, 502, 503, 504}


class GitHubError(RuntimeError):
    pass


class GitHub:
    def __init__(self, token: str, *, bot_login: str = "github-actions[bot]",
                 base_url: str = "https://api.github.com", max_attempts: int = 4,
                 client: httpx.AsyncClient | None = None):
        self.bot_login = bot_login
        self._max_attempts = max_attempts
        self._http = client or httpx.AsyncClient(
            base_url=base_url, timeout=30.0,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28"})

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- transport ---------------------------------------------------------
    async def _request(self, method: str, url: str, **kw) -> httpx.Response:
        for attempt in range(1, self._max_attempts + 1):
            try:
                r = await self._http.request(method, url, **kw)
            except httpx.TransportError as exc:
                if attempt == self._max_attempts:
                    raise GitHubError(f"{method} {url}: {exc}") from exc
                await asyncio.sleep(self._backoff(attempt))
                continue
            if r.status_code < 400:
                return r
            wait = self._rate_limit_wait(r)
            if wait is not None and attempt < self._max_attempts:
                log.warning("rate limited", extra={"url": url, "wait_s": wait})
                await asyncio.sleep(wait)
                continue
            if r.status_code in RETRYABLE and attempt < self._max_attempts:
                await asyncio.sleep(self._backoff(attempt))
                continue
            raise GitHubError(f"{method} {url} -> {r.status_code}: {r.text[:300]}")
        raise GitHubError(f"{method} {url}: retries exhausted")

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(30.0, 2 ** (attempt - 1)) + random.uniform(0, 0.5)

    @staticmethod
    def _rate_limit_wait(r: httpx.Response) -> float | None:
        if r.status_code not in (403, 429):
            return None
        if (ra := r.headers.get("retry-after")) is not None:  # secondary limit
            return min(float(ra), 120.0)
        if r.headers.get("x-ratelimit-remaining") == "0" and (reset := r.headers.get("x-ratelimit-reset")):
            import time
            return min(max(float(reset) - time.time(), 0.0) + 1.0, 120.0)
        return None

    async def _paginate(self, url: str, **params) -> list[dict]:
        items: list[dict] = []
        params = {"per_page": 100, **params}
        next_url: str | None = url
        while next_url:
            r = await self._request("GET", next_url, params=params if next_url == url else None)
            items.extend(r.json())
            next_url = r.links.get("next", {}).get("url")
        return items

    # -- reads -------------------------------------------------------------
    async def pull_request(self, repo: str, number: int) -> dict:
        return (await self._request("GET", f"/repos/{repo}/pulls/{number}")).json()

    async def pull_files(self, repo: str, number: int) -> list[dict]:
        return await self._paginate(f"/repos/{repo}/pulls/{number}/files")

    async def file_text(self, repo: str, path: str, ref: str) -> str | None:
        try:
            r = await self._request("GET", f"/repos/{repo}/contents/{path}", params={"ref": ref})
        except GitHubError as exc:
            if "-> 404" in str(exc):
                return None
            raise
        data = r.json()
        return base64.b64decode(data["content"]).decode("utf-8")

    async def posted_fingerprints(self, repo: str, number: int) -> frozenset[str]:
        """Fingerprints from OUR comments only. Filtering on the bot login means nobody
        can suppress a finding by pasting a fake marker into their own comment."""
        out: set[str] = set()
        for c in await self._paginate(f"/repos/{repo}/pulls/{number}/comments"):
            if (c.get("user") or {}).get("login") == self.bot_login:
                out |= extract_fingerprints(c.get("body") or "")
        return frozenset(out)

    async def already_reviewed(self, repo: str, number: int, head_sha: str) -> bool:
        """True if this bot already posted a PRism review on this exact commit.
        Closes the F2 gap: a retried 'partial review' job must not post a second summary."""
        for rv in await self._paginate(f"/repos/{repo}/pulls/{number}/reviews"):
            if ((rv.get("user") or {}).get("login") == self.bot_login
                    and rv.get("commit_id") == head_sha
                    and REVIEW_MARKER in (rv.get("body") or "")):
                return True
        return False

    # -- write -------------------------------------------------------------
    async def publish_review(self, repo: str, number: int, head_sha: str,
                             findings: list[Finding], summary: str) -> None:
        payload = {
            "commit_id": head_sha,
            "event": "COMMENT",  # the bot never approves or blocks; humans decide
            "body": summary,
            "comments": [{"path": f.file, "line": f.line, "side": "RIGHT", "body": comment_body(f)}
                         for f in findings],
        }
        url = f"/repos/{repo}/pulls/{number}/reviews"
        try:
            await self._request("POST", url, json=payload)
        except GitHubError as exc:
            if "-> 422" not in str(exc) or not findings:
                raise
            log.warning("inline comments rejected; posting summary only")
            payload["comments"] = []
            payload["body"] = summary.replace(
                REVIEW_MARKER, "_Inline comments could not be placed on this commit._\n\n" + REVIEW_MARKER)
            await self._request("POST", url, json=payload)
