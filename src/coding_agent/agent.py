"""Core coding agent conversation and tool-execution loop."""

from __future__ import annotations

import json
from typing import Any, Callable

from coding_agent.config import AgentConfig, AgentMode
from coding_agent.lm_studio import LMStudioClient
from coding_agent.tools import TOOL_DEFINITIONS, ConfirmCallback, ToolRunner, default_confirm

# =============================================================================
# PART 1 OF 3: THE INSTRUCTIONS (System Prompt & Behavioral Guidelines)
# Defines the agent's role, workspace boundaries, and how it should use tools.
# =============================================================================
SYSTEM_PROMPT = """You are a concise, careful local coding agent.
You work strictly inside the workspace directory: {workspace_root}
You must never attempt to read, write, or execute commands outside this directory or its subdirectories.

Available tools:
- read_file, list_files, search_files: inspect the codebase
- write_file, edit_file, delete_file: modify files
- run_command: run tests, linters, or shell commands inside the workspace

Always inspect relevant files before editing, make minimal clean changes, and verify with tests or commands when appropriate.
"""


class CodingAgent:
    """Multi-turn coding agent backed by LM Studio and workspace-sandboxed tools."""

    def __init__(
        self,
        config: AgentConfig | None = None,
        client: LMStudioClient | None = None,
        confirm_fn: ConfirmCallback = default_confirm,
        on_tool_call: Callable[[str, dict[str, Any], str], None] | None = None,
    ) -> None:
        self.config = config or AgentConfig()
        # PART 2 OF 3: THE MODEL (LM Studio LLM Client)
        # Handles reasoning, generating replies, and deciding which tools to call.
        self.client = client or LMStudioClient(
            base_url=self.config.base_url,
            timeout_seconds=self.config.timeout_seconds,
        )
        # PART 3 OF 3: THE TOOLS (Ability to Interact with the System)
        # Provides sandboxed file read/write/edit/delete and shell command execution.
        self.runner = ToolRunner(
            workspace_root=self.config.workspace_root,
            mode=self.config.mode,
            command_timeout_seconds=self.config.command_timeout_seconds,
            confirm_fn=confirm_fn,
        )
        self.on_tool_call = on_tool_call
        # Seed conversation history with PART 1 (THE INSTRUCTIONS).
        self.messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT.format(workspace_root=self.config.workspace_root),
            }
        ]

    @property
    def mode(self) -> AgentMode:
        return self.config.mode

    @property
    def model(self) -> str | None:
        return self.config.model

    def set_mode(self, mode: AgentMode) -> None:
        """Update the approval mode for both config and tool runner."""
        self.config.mode = mode
        self.runner.mode = mode

    def set_model(self, model_id: str) -> None:
        """Update the active model ID."""
        cleaned = model_id.strip()
        if not cleaned:
            raise ValueError("Model ID cannot be empty.")
        self.config.model = cleaned

    def list_models(self) -> list[str]:
        """Return available model IDs from the LM Studio server."""
        return self.client.list_models()

    def ensure_model(self) -> str:
        """Ensure a model is selected, auto-detecting from LM Studio if needed."""
        if not self.config.model:
            self.config.model = self.client.resolve_default_model()
        return self.config.model

    def reset(self) -> None:
        """Clear conversation history while keeping the system prompt."""
        self.messages = [self.messages[0]]

    def _get_model(self) -> str:
        return self.ensure_model()

    def run_turn(self, user_input: str) -> str:
        """Send a user message and run tool calls until the model produces a final reply."""
        self.messages.append({"role": "user", "content": user_input})
        model = self._get_model()

        for _ in range(self.config.max_turns):
            # Ask THE MODEL for the next response (passes instructions, history, and tool schemas).
            response = self.client.chat_completions(
                model=model,
                messages=self.messages,
                tools=TOOL_DEFINITIONS,
                temperature=self.config.temperature,
            )
            choices = response.get("choices") or []
            if not choices:
                raise RuntimeError(f"LM Studio returned no choices: {response}")

            message = choices[0].get("message", {})
            tool_calls = message.get("tool_calls") or []
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": message.get("content") or "",
            }
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            self.messages.append(assistant_msg)

            if not tool_calls:
                return assistant_msg["content"]

            for call in tool_calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError as exc:
                    result = f"Error: Could not parse tool arguments JSON: {exc}"
                else:
                    # Execute THE TOOLS requested by the model against the local workspace.
                    result = self.runner.execute(name, args)
                    if self.on_tool_call:
                        self.on_tool_call(name, args, result)

                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", name),
                        "content": result,
                    }
                )

        return f"Stopped after reaching max_turns ({self.config.max_turns})."
