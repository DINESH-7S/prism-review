from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

log = logging.getLogger("prism.llm")


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int


CompletionFn = Callable[..., Awaitable[Completion]]


async def litellm_completion(*, model: str, messages: list[dict], timeout: float) -> Completion:
    import litellm  # imported lazily so tests and the diff engine need no provider SDK

    r = await litellm.acompletion(
        model=model, messages=messages, timeout=timeout, temperature=0,
        response_format={"type": "json_object"},
    )
    usage = r.usage
    return Completion(r.choices[0].message.content or "", usage.prompt_tokens, usage.completion_tokens)


def parse_json_object(text: str) -> dict:
    """Parse a JSON object, tolerating code fences and surrounding prose."""
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise TypeError("model output is not a JSON object")
    return data


class Gateway:
    def __init__(self, *, models: list[str], token_budget: int, concurrency: int = 3,
                 timeout_s: float = 60.0, attempts: int = 3,
                 complete: CompletionFn = litellm_completion,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.models = models  # primary first, then fallbacks
        self.budget = token_budget  # hard cap on tokens for one pull request
        self.used = 0
        self._sem = asyncio.Semaphore(concurrency)
        self._timeout, self._attempts = timeout_s, attempts
        self._complete, self._sleep = complete, sleep

    async def json(self, messages: list[dict]) -> dict:
        last_exc: Exception | None = None
        for model in self.models:
            for attempt in range(1, self._attempts + 1):
                if self.used >= self.budget:
                    raise BudgetExceeded(f"used {self.used} of {self.budget} tokens")
                try:
                    async with self._sem:
                        c = await asyncio.wait_for(
                            self._complete(model=model, messages=messages, timeout=self._timeout),
                            self._timeout + 5)
                    self.used += c.input_tokens + c.output_tokens
                    return parse_json_object(c.text)
                except (json.JSONDecodeError, TypeError) as exc:
                    last_exc = exc  # malformed output: retry same model immediately
                except Exception as exc:  # noqa: BLE001 provider timeouts, 429s, 5xx vary by SDK
                    last_exc = exc
                    await self._sleep(min(20.0, 2 ** attempt))
                log.warning("llm attempt failed",
                            extra={"model": model, "attempt": attempt, "error": type(last_exc).__name__})
        raise RuntimeError(f"all models failed: {last_exc!r}")
