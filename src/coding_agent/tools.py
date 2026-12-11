"""Workspace-sandboxed tools and mode-based permission handling."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from coding_agent.config import AgentMode
from coding_agent.sandbox import WorkspaceBoundaryError, resolve_workspace_path, validate_command


class ToolCategory(str, Enum):
    """Risk category used by approval modes."""

    READ = "read"
    EDIT = "edit"
    DELETE = "delete"
    COMMAND = "command"


ConfirmCallback = Callable[[str, dict[str, Any]], bool]


def default_confirm(tool_name: str, args: dict[str, Any]) -> bool:
    """Interactive terminal prompt for approving a tool call."""
    if tool_name == "write_file":
        path = args.get("path", "")
        content = str(args.get("content", ""))
        preview = content if len(content) <= 300 else content[:297] + "..."
        print(f"\n[Accept write_file] {path}\n{preview}")
    elif tool_name == "edit_file":
        path = args.get("path", "")
        old_text = str(args.get("old_text", ""))
        new_text = str(args.get("new_text", ""))
        print(f"\n[Accept edit_file] {path}\n- {old_text}\n+ {new_text}")
    else:
        summary = json.dumps(args, ensure_ascii=False)
        if len(summary) > 200:
            summary = summary[:197] + "..."
        print(f"\n[Approve {tool_name}] {summary}")
    try:
        answer = input("Proceed? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def is_auto_approved(category: ToolCategory, mode: AgentMode) -> bool:
    """Return True if a tool category is automatically approved in the given mode."""
    if mode == AgentMode.AUTO:
        return True
    if mode in {AgentMode.ACCEPT_EDITS, AgentMode.ASK}:
        return category == ToolCategory.READ
    return False


# =============================================================================
# PART 3 OF 3: THE TOOLS (Ability to Interact with the System)
# JSON schemas exposed to the model for reading/writing files and running
# workspace-sandboxed shell commands.
# =============================================================================
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or workspace path to the file."},
                    "start_line": {"type": "integer", "description": "Optional 1-based start line."},
                    "end_line": {"type": "integer", "description": "Optional 1-based inclusive end line."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or workspace path to the file."},
                    "content": {"type": "string", "description": "Full file contents to write."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact substring in a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or workspace path to the file."},
                    "old_text": {"type": "string", "description": "Exact existing text to replace."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or workspace path to the file."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and directories inside a workspace directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (default '.')."},
                    "recursive": {"type": "boolean", "description": "List recursively (default false)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for a regex pattern in files inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regular expression pattern to search for."},
                    "path": {"type": "string", "description": "Directory or file path to search (default '.')."},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command inside the workspace root directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute."},
                },
                "required": ["command"],
            },
        },
    },
]

TOOL_CATEGORIES: dict[str, ToolCategory] = {
    "read_file": ToolCategory.READ,
    "list_files": ToolCategory.READ,
    "search_files": ToolCategory.READ,
    "write_file": ToolCategory.EDIT,
    "edit_file": ToolCategory.EDIT,
    "delete_file": ToolCategory.DELETE,
    "run_command": ToolCategory.COMMAND,
}


# PART 3 OF 3: THE TOOLS (System Execution & Approval Enforcement)
@dataclass
class ToolRunner:
    """Executes workspace-sandboxed tools with mode-based approval."""

    workspace_root: Path
    mode: AgentMode = AgentMode.ACCEPT_EDITS
    command_timeout_seconds: int = 60
    confirm_fn: ConfirmCallback = default_confirm

    def __post_init__(self) -> None:
        self.workspace_root = Path(self.workspace_root).resolve()

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        """Validate, authorize, and execute a named tool, returning a text result."""
        category = TOOL_CATEGORIES.get(name)
        if category is None:
            return f"Error: Unknown tool {name!r}."

        try:
            # Validate workspace boundaries before asking for user confirmation.
            self._validate_args(name, arguments)

            if not is_auto_approved(category, self.mode):
                if not self.confirm_fn(name, arguments):
                    return f"Cancelled: user declined to run {name}."

            handler = getattr(self, f"_tool_{name}")
            return handler(**arguments)
        except WorkspaceBoundaryError as exc:
            return f"Security error: {exc}"
        except TypeError as exc:
            return f"Error: Invalid arguments for {name}: {exc}"
        except Exception as exc:  # pragma: no cover - defensive fallback
            return f"Error executing {name}: {exc}"

    def _validate_args(self, name: str, arguments: dict[str, Any]) -> None:
        if name in {"read_file", "write_file", "edit_file", "delete_file"}:
            resolve_workspace_path(self.workspace_root, str(arguments.get("path", "")))
        elif name in {"list_files", "search_files"}:
            resolve_workspace_path(self.workspace_root, str(arguments.get("path", ".")))
        elif name == "run_command":
            validate_command(self.workspace_root, str(arguments.get("command", "")))

    def _rel(self, path: Path) -> str:
        return "." if path == self.workspace_root else str(path.relative_to(self.workspace_root))

    def _tool_read_file(
        self,
        path: str,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        if not target.is_file():
            return f"Error: File not found: {self._rel(target)}"

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start_line or 1)
        end = min(len(lines), end_line or len(lines))
        if start > end and lines:
            return f"Error: start_line ({start}) > end_line ({end})."

        numbered = [f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)]
        return "\n".join(numbered) if numbered else "(empty file)"

    def _tool_write_file(self, path: str, content: str) -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {self._rel(target)}."

    def _tool_edit_file(self, path: str, old_text: str, new_text: str) -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        if not target.is_file():
            return f"Error: File not found: {self._rel(target)}"

        original = target.read_text(encoding="utf-8")
        count = original.count(old_text)
        if count == 0:
            return f"Error: old_text not found in {self._rel(target)}."
        if count > 1:
            return (
                f"Error: old_text matched {count} times in {self._rel(target)}. "
                "Provide more surrounding context to make the match unique."
            )

        updated = original.replace(old_text, new_text, 1)
        target.write_text(updated, encoding="utf-8")
        return f"Updated {self._rel(target)}."

    def _tool_delete_file(self, path: str) -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        if not target.exists():
            return f"Error: File not found: {self._rel(target)}"
        if target.is_dir():
            return f"Error: {self._rel(target)} is a directory, not a file."
        target.unlink()
        return f"Deleted {self._rel(target)}."

    def _tool_list_files(self, path: str = ".", recursive: bool = False) -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        if not target.is_dir():
            return f"Error: Not a directory: {self._rel(target)}"

        entries: list[str] = []
        if recursive:
            for root_dir, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(d for d in dirnames if d != ".git")
                root_path = Path(root_dir)
                for fname in sorted(filenames):
                    entries.append(self._rel(root_path / fname))
                    if len(entries) >= 500:
                        entries.append("... (truncated at 500 entries)")
                        return "\n".join(entries)
        else:
            for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
                if child.name == ".git":
                    continue
                suffix = "/" if child.is_dir() else ""
                entries.append(f"{self._rel(child)}{suffix}")

        return "\n".join(entries) if entries else "(empty directory)"

    def _tool_search_files(self, pattern: str, path: str = ".") -> str:
        target = resolve_workspace_path(self.workspace_root, path)
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return f"Error: Invalid regex pattern: {exc}"

        files: list[Path] = []
        if target.is_file():
            files = [target]
        elif target.is_dir():
            for root_dir, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(d for d in dirnames if d != ".git")
                for fname in sorted(filenames):
                    files.append(Path(root_dir) / fname)
        else:
            return f"Error: Path not found: {self._rel(target)}"

        matches: list[str] = []
        for file_path in files:
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for idx, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append(f"{self._rel(file_path)}:{idx}: {line}")
                    if len(matches) >= 200:
                        matches.append("... (truncated at 200 matches)")
                        return "\n".join(matches)

        return "\n".join(matches) if matches else "No matches found."

    def _tool_run_command(self, command: str) -> str:
        validate_command(self.workspace_root, command)
        completed = subprocess.run(
            command,
            shell=True,
            cwd=str(self.workspace_root),
            capture_output=True,
            text=True,
            timeout=self.command_timeout_seconds,
        )
        parts = [f"exit_code: {completed.returncode}"]
        if completed.stdout:
            parts.append(f"stdout:\n{completed.stdout.rstrip()}")
        if completed.stderr:
            parts.append(f"stderr:\n{completed.stderr.rstrip()}")
        return "\n".join(parts)
