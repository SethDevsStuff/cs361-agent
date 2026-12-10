"""Configuration types for the local coding agent."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class AgentMode(str, Enum):
    """Approval modes controlling how tool calls are authorized."""

    AUTO = "auto"
    ACCEPT_EDITS = "accept-edits"
    ASK = "ask"

    @classmethod
    def from_str(cls, value: str) -> "AgentMode":
        """Parse a mode string, accepting underscores or hyphens."""
        normalized = value.strip().lower().replace("_", "-")
        for member in cls:
            if member.value == normalized:
                return member
        valid = ", ".join(m.value for m in cls)
        raise ValueError(f"Invalid mode {value!r}. Expected one of: {valid}")


@dataclass
class AgentConfig:
    """Runtime configuration for CodingAgent."""

    workspace_root: Path = field(default_factory=Path.cwd)
    base_url: str = field(
        default_factory=lambda: os.environ.get("LM_STUDIO_BASE_URL", "http://localhost:1234/v1")
    )
    model: str | None = field(
        default_factory=lambda: os.environ.get("LM_STUDIO_MODEL") or None
    )
    mode: AgentMode = AgentMode.ACCEPT_EDITS
    max_turns: int = 20
    temperature: float = 0.2
    timeout_seconds: int = 120
    command_timeout_seconds: int = 60

    def __post_init__(self) -> None:
        self.workspace_root = Path(self.workspace_root).resolve()
        self.base_url = self.base_url.rstrip("/")
