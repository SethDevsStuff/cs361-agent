"""Unit tests for CodingAgent tool-calling loop with a mocked LM Studio client."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from coding_agent.agent import CodingAgent
from coding_agent.config import AgentConfig, AgentMode


class FakeLMStudioClient:
    """Stub LMStudioClient returning scripted responses."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def resolve_default_model(self) -> str:
        return "fake-local-model"

    def chat_completions(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        self.requests.append({"model": model, "messages": list(messages), "tools": tools})
        return self.responses.pop(0)


class CodingAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_agent_executes_tool_call_and_returns_final_reply(self) -> None:
        fake_client = FakeLMStudioClient(
            [
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "write_file",
                                            "arguments": json.dumps(
                                                {"path": "hello.py", "content": "print('hello')\n"}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Created hello.py.",
                            }
                        }
                    ]
                },
            ]
        )

        config = AgentConfig(workspace_root=self.workspace, mode=AgentMode.ACCEPT_EDITS)
        agent = CodingAgent(config=config, client=fake_client)  # type: ignore[arg-type]

        reply = agent.run_turn("Create hello.py")
        self.assertEqual(reply, "Created hello.py.")
        self.assertEqual((self.workspace / "hello.py").read_text(encoding="utf-8"), "print('hello')\n")
        self.assertEqual(len(fake_client.requests), 2)

    def test_mode_switching(self) -> None:
        fake_client = FakeLMStudioClient([])
        config = AgentConfig(workspace_root=self.workspace, mode=AgentMode.ACCEPT_EDITS)
        agent = CodingAgent(config=config, client=fake_client)  # type: ignore[arg-type]

        agent.set_mode(AgentMode.AUTO)
        self.assertEqual(agent.mode, AgentMode.AUTO)
        self.assertEqual(agent.runner.mode, AgentMode.AUTO)


if __name__ == "__main__":
    unittest.main()
