"""Workspace sandboxing utilities to restrict operations to the workspace directory."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path


class WorkspaceBoundaryError(PermissionError):
    """Raised when a path or command attempts to escape the workspace directory."""


_TRAVERSAL_RE = re.compile(r"(^|[\\/\s\"'=;(&|])\.\.([\\/\s\"';)&|]|$)")
_HOME_RE = re.compile(r"(^|[\s\"'=;(&|])~([\\/]|$|\s)")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_ENV_ESCAPE_RE = re.compile(
    r"(\$\{?(?:HOME|USERPROFILE|APPDATA|LOCALAPPDATA|TEMP|TMP|TMPDIR|SystemRoot|WINDIR)\}?|"
    r"%(?:HOME|USERPROFILE|APPDATA|LOCALAPPDATA|TEMP|TMP|SystemRoot|WINDIR)%)",
    re.IGNORECASE,
)


def resolve_workspace_path(workspace_root: Path, raw_path: str) -> Path:
    """Resolve a path and verify it stays within workspace_root (and its subdirectories).

    Follows symlinks via Path.resolve() so symlink escapes are also blocked.
    """
    if not raw_path or not raw_path.strip():
        raise WorkspaceBoundaryError("Path cannot be empty.")

    root = Path(workspace_root).resolve()
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = root / candidate

    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise WorkspaceBoundaryError(f"Unable to resolve path {raw_path!r}: {exc}") from exc

    if resolved != root and not resolved.is_relative_to(root):
        raise WorkspaceBoundaryError(
            f"Access denied: {raw_path!r} resolves to {resolved}, which is outside workspace {root}."
        )
    return resolved


def _split_tokens(command: str) -> list[str]:
    """Split a command string into tokens for inspection."""
    # Split on shell operators first so redirections like `>../foo` are separated cleanly.
    normalized = re.sub(r"([><|;&]+)", r" \1 ", command)
    try:
        return shlex.split(normalized, posix=(os.name != "nt"))
    except ValueError:
        return normalized.split()


def _looks_like_external_path(token: str) -> bool:
    """Return True if token looks like an absolute, UNC, or drive-qualified path."""
    if not token:
        return False
    if token.startswith(("/", "\\")):
        return True
    if _DRIVE_RE.match(token):
        return True
    return False


def validate_command(workspace_root: Path, command: str) -> None:
    """Validate that a shell command does not reference paths outside workspace_root.

    Raises WorkspaceBoundaryError if parent traversal, home shortcuts, external
    environment variables, or absolute paths outside workspace_root are detected.
    """
    if not command or not command.strip():
        raise WorkspaceBoundaryError("Command cannot be empty.")

    root = Path(workspace_root).resolve()

    if _TRAVERSAL_RE.search(command):
        raise WorkspaceBoundaryError(
            "Command blocked: parent directory traversal ('..') is not allowed."
        )

    if _HOME_RE.search(command):
        raise WorkspaceBoundaryError(
            "Command blocked: home directory references ('~') are not allowed."
        )

    if _ENV_ESCAPE_RE.search(command):
        raise WorkspaceBoundaryError(
            "Command blocked: references to external system/user environment paths are not allowed."
        )

    for raw_token in _split_tokens(command):
        token = raw_token.strip("\"'")
        # Handle flag=path forms such as --output=/tmp/x
        if "=" in token and not token.startswith("="):
            _, rhs = token.split("=", 1)
            if _looks_like_external_path(rhs):
                resolve_workspace_path(root, rhs)
            continue

        if _looks_like_external_path(token):
            resolve_workspace_path(root, token)
