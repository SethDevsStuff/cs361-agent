"""Minimal pure-stdlib client for LM Studio's OpenAI-compatible HTTP API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class LMStudioError(RuntimeError):
    """Raised when communication with the local LM Studio server fails."""


# =============================================================================
# PART 2 OF 3: THE MODEL (LM Studio HTTP Client)
# Communicates with the local LM Studio LLM server for model discovery and
# chat completions.
# =============================================================================
class LMStudioClient:
    """HTTP client for LM Studio (/v1/models and /v1/chat/completions)."""

    def __init__(
        self,
        base_url: str = "http://localhost:1234/v1",
        api_key: str = "lm-studio",
        timeout_seconds: int = 120,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)

        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise LMStudioError(f"LM Studio HTTP {exc.code} at {url}: {body}") from exc
        except urllib.error.URLError as exc:
            raise LMStudioError(
                f"Could not connect to LM Studio at {url}: {exc.reason}. "
                "Ensure LM Studio's Local Server is running."
            ) from exc

        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LMStudioError(f"Invalid JSON response from LM Studio: {raw[:200]}") from exc

    def list_models(self) -> list[str]:
        """Return model IDs currently exposed by LM Studio."""
        data = self._request("GET", "/models")
        models = data.get("data", [])
        return [m["id"] for m in models if isinstance(m, dict) and "id" in m]

    def resolve_default_model(self) -> str:
        """Pick the first loaded model from /v1/models, falling back to 'local-model'."""
        try:
            models = self.list_models()
            if models:
                return models[0]
        except LMStudioError:
            pass
        return "local-model"

    def chat_completions(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Send a chat completion request to LM Studio."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return self._request("POST", "/chat/completions", payload)
