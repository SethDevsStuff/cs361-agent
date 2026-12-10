"""Command-line interface and interactive REPL for the local coding agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from coding_agent.agent import CodingAgent
from coding_agent.config import AgentConfig, AgentMode
from coding_agent.lm_studio import LMStudioError

HELP_TEXT = """Commands:
  /mode <auto|accept-edits|ask>  Switch approval mode
  /model                         Show current model
  /clear                         Reset conversation history
  /help                          Show this help message
  /exit                          Exit the agent
"""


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


def _print_tool_call(name: str, args: dict[str, object], result: str) -> None:
    preview = result.splitlines()[0] if result else ""
    if len(preview) > 120:
        preview = preview[:117] + "..."
    print(f"  [tool:{name}] {args} -> {preview}")


def _handle_slash_command(agent: CodingAgent, line: str) -> bool:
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
        print("Conversation cleared.")
    elif cmd == "/model":
        print(f"Model: {agent.config.model or '(auto-detect on first request)'}")
    elif cmd == "/mode":
        if not arg:
            print(f"Current mode: {agent.mode.value}")
        else:
            try:
                new_mode = AgentMode.from_str(arg)
                agent.set_mode(new_mode)
                print(f"Switched mode to: {new_mode.value}")
            except ValueError as exc:
                print(f"Error: {exc}")
    else:
        print(f"Unknown command: {cmd}. Type /help for available commands.")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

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
    agent = CodingAgent(config=config, on_tool_call=_print_tool_call)

    if args.prompt:
        try:
            reply = agent.run_turn(args.prompt)
        except LMStudioError as exc:
            print(f"LM Studio error: {exc}", file=sys.stderr)
            return 1
        print(reply)
        return 0

    print(
        f"Coding Agent | workspace={config.workspace_root} | "
        f"mode={agent.mode.value} | base_url={config.base_url}"
    )
    print("Type /help for commands or /exit to quit.\n")

    while True:
        try:
            user_input = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_input:
            continue
        if user_input.startswith("/"):
            if not _handle_slash_command(agent, user_input):
                break
            continue

        try:
            reply = agent.run_turn(user_input)
            print(f"\nagent> {reply}\n")
        except LMStudioError as exc:
            print(f"\nLM Studio error: {exc}\n", file=sys.stderr)
        except Exception as exc:
            print(f"\nError: {exc}\n", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
