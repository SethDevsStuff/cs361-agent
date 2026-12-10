"""Unit tests for workspace sandboxing."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from coding_agent.sandbox import WorkspaceBoundaryError, resolve_workspace_path, validate_command


class SandboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name).resolve()
        self.subdir = self.workspace / "sub"
        self.subdir.mkdir()
        (self.subdir / "file.txt").write_text("hello", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_allows_current_and_subdirectories(self) -> None:
        self.assertEqual(resolve_workspace_path(self.workspace, "."), self.workspace)
        self.assertEqual(
            resolve_workspace_path(self.workspace, "sub/file.txt"),
            self.subdir / "file.txt",
        )
        self.assertEqual(
            resolve_workspace_path(self.workspace, str(self.subdir / "new.txt")),
            self.subdir / "new.txt",
        )

    def test_blocks_parent_traversal_and_external_paths(self) -> None:
        for bad in ["", "   ", "..", "../secret.txt", "sub/../../outside.txt"]:
            with self.assertRaises(WorkspaceBoundaryError, msg=f"Expected block for {bad!r}"):
                resolve_workspace_path(self.workspace, bad)

        outside = self.workspace.parent / "outside.txt"
        with self.assertRaises(WorkspaceBoundaryError):
            resolve_workspace_path(self.workspace, str(outside))

    def test_blocks_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as outside_dir:
            outside_file = Path(outside_dir) / "secret.txt"
            outside_file.write_text("secret", encoding="utf-8")
            link_path = self.workspace / "escape_link.txt"
            try:
                os.symlink(outside_file, link_path)
            except OSError:
                self.skipTest("Symlink creation requires elevated privileges on this OS")

            with self.assertRaises(WorkspaceBoundaryError):
                resolve_workspace_path(self.workspace, "escape_link.txt")

    def test_validate_command_allows_safe_commands(self) -> None:
        validate_command(self.workspace, "python -m unittest")
        validate_command(self.workspace, f"python {self.subdir / 'file.txt'}")
        validate_command(self.workspace, "git status")

    def test_validate_command_blocks_escapes(self) -> None:
        bad_commands = [
            "",
            "cat ../secret.txt",
            "cd .. && ls",
            "ls ~/Documents",
            "echo hi > ../out.txt",
            "type %USERPROFILE%\\secret.txt",
            "cat $HOME/.ssh/id_rsa",
        ]
        for cmd in bad_commands:
            with self.assertRaises(WorkspaceBoundaryError, msg=f"Expected block for {cmd!r}"):
                validate_command(self.workspace, cmd)

        outside_path = str(self.workspace.parent / "outside.txt")
        with self.assertRaises(WorkspaceBoundaryError):
            validate_command(self.workspace, f"python {outside_path}")


if __name__ == "__main__":
    unittest.main()
