"""Command-line interface and interactive REPL for the local coding agent."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Sequence

from coding_agent.agent import CodingAgent
from coding_agent.config import AgentConfig, AgentMode
from coding_agent.lm_studio import LMStudioError

HELP_TEXT = """Commands:
  /mode <auto|accept-edits|ask>  Switch approval mode
  /model [number|model-id]       List available server models or switch model
  /clear                         Reset conversation history
  /help                          Show this help message
  /exit                          Exit the agent
"""

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_MAGENTA = "\x1b[35m"
_RED = "\x1b[31m"
_BG_STATUS = "\x1b[48;5;236m\x1b[38;5;252m"


def _enable_ansi_vt() -> bool:
    """Enable ANSI escape sequences on Windows consoles when stdout is a TTY."""
    if not sys.stdout.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


def _style(text: str, code: str, use_ansi: bool) -> str:
    return f"{code}{text}{_RESET}" if use_ansi else text


def _format_status_text(agent: CodingAgent) -> str:
    model_name = agent.model or "auto-detect"
    return f" model: {model_name} | mode: {agent.mode.value} "


def _render_bottom_corner_status(agent: CodingAgent, use_ansi: bool) -> None:
    """Draw the active model and mode badge in the bottom-right corner of the terminal."""
    if not use_ansi or not sys.stdout.isatty():
        return
    plain = _format_status_text(agent)
    cols, rows = shutil.get_terminal_size((80, 24))
    if len(plain) >= cols:
        plain = plain[: max(1, cols - 1)]
    col = max(1, cols - len(plain) + 1)
    # Save cursor, jump to bottom-right corner, draw badge, restore cursor.
    sys.stdout.write(f"\x1b[s\x1b[{rows};{col}H{_BG_STATUS}{plain}{_RESET}\x1b[u")
    sys.stdout.flush()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coding-agent",
        description="Simple local coding agent communicating with LM Studio.",
    )
    parser.add_argument(
        "--mode",
        type=AgentMode.from_str,
        default=AgentMode.ACCEPT_EDITS,
        help="Approval mode: auto, accept-edits (default), or ask.",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="LM Studio OpenAI-compatible base URL (default: http://localhost:1234/v1).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model ID in LM Studio (defaults to first loaded model).",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Workspace root directory (default: current directory).",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=20,
        help="Maximum tool-calling turns per prompt (default: 20).",
    )
    parser.add_argument(
        "-p",
        "--prompt",
        default=None,
        help="Run a single prompt non-interactively and exit.",
    )
    return parser


def _print_tool_call(name: str, args: dict[str, object], result: str, use_ansi: bool = False) -> None:
    preview = result.splitlines()[0] if result else ""
    if len(preview) > 120:
        preview = preview[:117] + "..."
    tag = _style(f"[tool:{name}]", _YELLOW, use_ansi)
    print(f"  {tag} {args} -> {_style(preview, _DIM, use_ansi)}")


def _handle_model_command(
    agent: CodingAgent,
    arg: str,
    cached_models: list[str],
    use_ansi: bool,
) -> None:
    """List server models and/or switch the active model."""
    models: list[str] = list(cached_models)
    try:
        models = agent.list_models()
        cached_models[:] = models
    except LMStudioError as exc:
        if not arg:
            print(_style(f"Could not fetch models from LM Studio: {exc}", _RED, use_ansi))
            print(f"Current model: {agent.model or '(auto-detect on first request)'}")
            return

    if arg:
        chosen = arg
        if arg.isdigit():
            idx = int(arg) - 1
            if 0 <= idx < len(models):
                chosen = models[idx]
            else:
                print(_style(f"Invalid model number {arg}.", _RED, use_ansi))
                return
        agent.set_model(chosen)
        print(_style(f"Switched model to: {chosen}", _GREEN, use_ansi))
        return

    current = agent.model
    print(_style("Available models on LM Studio:", _CYAN + _BOLD, use_ansi))
    if not models:
        print("  (none reported by /v1/models)")
    else:
        for idx, model_id in enumerate(models, start=1):
            marker = _style("*", _GREEN + _BOLD, use_ansi) if model_id == current else " "
            label = _style(model_id, _BOLD, use_ansi) if model_id == current else model_id
            print(f"  {marker} [{idx}] {label}")

    print(f"Current model: {current or '(auto-detect on first request)'}")
    if models:
        try:
            selection = input("Select model number/id (Enter to keep current): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if selection:
            _handle_model_command(agent, selection, cached_models, use_ansi)


def _handle_slash_command(
    agent: CodingAgent,
    line: str,
    cached_models: list[str],
    use_ansi: bool,
) -> bool:
    """Handle REPL slash commands. Returns False when the REPL should exit."""
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/exit", "/quit"}:
        return False
    if cmd == "/help":
        print(HELP_TEXT)
    elif cmd == "/clear":
        agent.reset()
        print(_style("Conversation cleared.", _DIM, use_ansi))
    elif cmd == "/model":
        _handle_model_command(agent, arg, cached_models, use_ansi)
    elif cmd == "/mode":
        if not arg:
            print(f"Current mode: {agent.mode.value}")
        else:
            try:
                new_mode = AgentMode.from_str(arg)
                agent.set_mode(new_mode)
                print(_style(f"Switched mode to: {new_mode.value}", _GREEN, use_ansi))
            except ValueError as exc:
                print(_style(f"Error: {exc}", _RED, use_ansi))
    else:
        print(_style(f"Unknown command: {cmd}. Type /help for available commands.", _RED, use_ansi))
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    use_ansi = _enable_ansi_vt()

    config_kwargs: dict[str, object] = {
        "workspace_root": args.workspace,
        "mode": args.mode,
        "max_turns": args.max_turns,
    }
    if args.base_url:
        config_kwargs["base_url"] = args.base_url
    if args.model:
        config_kwargs["model"] = args.model

    config = AgentConfig(**config_kwargs)  # type: ignore[arg-type]
    agent = CodingAgent(
        config=config,
        on_tool_call=lambda n, a, r: _print_tool_call(n, a, r, use_ansi=use_ansi),
    )

    if args.prompt:
        try:
            reply = agent.run_turn(args.prompt)
        except LMStudioError as exc:
            print(f"LM Studio error: {exc}", file=sys.stderr)
            return 1
        print(reply)
        return 0

    if not agent.model:
        try:
            agent.ensure_model()
        except LMStudioError:
            pass

    cached_models: list[str] = []
    title = _style("Coding Agent", _CYAN + _BOLD, use_ansi)
    print(
        f"{title} | workspace={config.workspace_root} | "
        f"mode={_style(agent.mode.value, _MAGENTA, use_ansi)} | "
        f"model={_style(agent.model or 'auto-detect', _GREEN, use_ansi)}"
    )
    print(_style("Type /help for commands, /model to switch models, or /exit to quit.\n", _DIM, use_ansi))

    while True:
        _render_bottom_corner_status(agent, use_ansi)
        prompt_label = _style("you> ", _CYAN + _BOLD, use_ansi)
        try:
            user_input = input(prompt_label).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_input:
            continue
        if user_input.startswith("/"):
            if not _handle_slash_command(agent, user_input, cached_models, use_ansi):
                break
            continue

        try:
            reply = agent.run_turn(user_input)
            agent_label = _style("agent>", _GREEN + _BOLD, use_ansi)
            print(f"\n{agent_label} {reply}\n")
        except LMStudioError as exc:
            print(_style(f"\nLM Studio error: {exc}\n", _RED, use_ansi), file=sys.stderr)
        except Exception as exc:
            print(_style(f"\nError: {exc}\n", _RED, use_ansi), file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
