from __future__ import annotations

from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .diff import DEFAULT_IGNORE


class AgentToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    min_confidence: float | None = Field(default=None, ge=0, le=1)


class RepoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # typos in config fail loudly
    version: Literal[1] = 1
    min_confidence: float = Field(default=0.6, ge=0, le=1)
    max_comments: int = Field(default=15, ge=1, le=50)
    ignore: list[str] = Field(default_factory=lambda: list(DEFAULT_IGNORE))
    security: AgentToggle = AgentToggle()
    performance: AgentToggle = AgentToggle()
    tests: AgentToggle = AgentToggle(enabled=False)


def load_config(text: str | None) -> RepoConfig:
    """None (file missing, HTTP 404) means defaults."""
    if text is None or not text.strip():
        return RepoConfig()
    return RepoConfig.model_validate(yaml.safe_load(text) or {})
