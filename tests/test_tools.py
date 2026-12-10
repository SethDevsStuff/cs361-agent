"""Unit tests for tools and approval modes (auto, accept-edits, ask)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from coding_agent.config import AgentMode
from coding_agent.tools import ToolRunner


class ToolRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_write_edit_read_delete_flow(self) -> None:
        runner = ToolRunner(self.workspace, mode=AgentMode.AUTO)

        write_res = runner.execute("write_file", {"path": "pkg/mod.py", "content": "x = 1\n"})
        self.assertIn("Wrote", write_res)

        edit_res = runner.execute(
            "edit_file", {"path": "pkg/mod.py", "old_text": "x = 1", "new_text": "x = 2"}
        )
        self.assertIn("Updated", edit_res)

        read_res = runner.execute("read_file", {"path": "pkg/mod.py"})
        self.assertIn("1: x = 2", read_res)

        list_res = runner.execute("list_files", {"path": ".", "recursive": True})
        self.assertIn("mod.py", list_res)

        search_res = runner.execute("search_files", {"pattern": "x = 2"})
        self.assertIn("mod.py:1: x = 2", search_res)

        del_res = runner.execute("delete_file", {"path": "pkg/mod.py"})
        self.assertIn("Deleted", del_res)

    def test_accept_edits_mode_prompts_for_edits_and_commands(self) -> None:
        prompts: list[str] = []

        def deny_confirm(name: str, _args: dict) -> bool:
            prompts.append(name)
            return False

        runner = ToolRunner(self.workspace, mode=AgentMode.ACCEPT_EDITS, confirm_fn=deny_confirm)

        # File write should prompt and be cancelled when confirm_fn returns False
        res = runner.execute("write_file", {"path": "a.txt", "content": "hello"})
        self.assertIn("Cancelled", res)
        self.assertEqual(prompts, ["write_file"])

        # Seed file via auto-approval callback to test edit/read/delete
        (self.workspace / "a.txt").write_text("hello", encoding="utf-8")

        # Read should succeed without prompting
        read_res = runner.execute("read_file", {"path": "a.txt"})
        self.assertIn("hello", read_res)
        self.assertEqual(prompts, ["write_file"])

        # Edit should prompt and be cancelled when confirm_fn returns False
        edit_res = runner.execute(
            "edit_file", {"path": "a.txt", "old_text": "hello", "new_text": "world"}
        )
        self.assertIn("Cancelled", edit_res)
        self.assertEqual(prompts, ["write_file", "edit_file"])

        # Command should prompt and be cancelled when confirm_fn returns False
        cmd_res = runner.execute("run_command", {"command": "echo hi"})
        self.assertIn("Cancelled", cmd_res)
        self.assertEqual(prompts, ["write_file", "edit_file", "run_command"])

        # Delete should prompt and be cancelled when confirm_fn returns False
        del_res = runner.execute("delete_file", {"path": "a.txt"})
        self.assertIn("Cancelled", del_res)
        self.assertEqual(prompts, ["write_file", "edit_file", "run_command", "delete_file"])

        # When confirm_fn returns True, edit proceeds
        approve_runner = ToolRunner(
            self.workspace, mode=AgentMode.ACCEPT_EDITS, confirm_fn=lambda *_: True
        )
        ok_res = approve_runner.execute(
            "edit_file", {"path": "a.txt", "old_text": "hello", "new_text": "world"}
        )
        self.assertIn("Updated", ok_res)
        self.assertEqual((self.workspace / "a.txt").read_text(encoding="utf-8"), "world")

    def test_auto_mode_never_prompts_within_workspace(self) -> None:
        prompts: list[str] = []

        def fail_if_called(name: str, _args: dict) -> bool:
            prompts.append(name)
            return False

        runner = ToolRunner(self.workspace, mode=AgentMode.AUTO, confirm_fn=fail_if_called)
        self.assertIn("Wrote", runner.execute("write_file", {"path": "a.txt", "content": "hi"}))
        self.assertIn("Deleted", runner.execute("delete_file", {"path": "a.txt"}))
        self.assertEqual(prompts, [])

    def test_ask_mode_prompts_for_edits(self) -> None:
        prompts: list[str] = []

        def deny_confirm(name: str, _args: dict) -> bool:
            prompts.append(name)
            return False

        runner = ToolRunner(self.workspace, mode=AgentMode.ASK, confirm_fn=deny_confirm)
        res = runner.execute("write_file", {"path": "a.txt", "content": "hi"})
        self.assertIn("Cancelled", res)
        self.assertEqual(prompts, ["write_file"])

    def test_security_error_before_confirmation(self) -> None:
        prompts: list[str] = []

        def record_confirm(name: str, _args: dict) -> bool:
            prompts.append(name)
            return True

        runner = ToolRunner(self.workspace, mode=AgentMode.ASK, confirm_fn=record_confirm)
        res = runner.execute("write_file", {"path": "../escape.txt", "content": "bad"})
        self.assertIn("Security error", res)
        self.assertEqual(prompts, [])


if __name__ == "__main__":
    unittest.main()
