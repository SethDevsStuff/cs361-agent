# Local Coding Agent for LM Studio

A simple Python coding agent that communicates with a local [LM Studio](https://lmstudio.ai/) server using its OpenAI-compatible API (`/v1/chat/completions`), with strict workspace sandboxing and configurable approval modes.

## Features

- **Zero external runtime dependencies**: Uses Python's standard library (`urllib`, `json`, `pathlib`, `subprocess`).
- **LM Studio integration**: Connects to `http://localhost:1234/v1` by default (configurable via `--base-url` or `LM_STUDIO_BASE_URL`).
- **Strict workspace sandboxing**:
  - All file tools (`read_file`, `write_file`, `edit_file`, `delete_file`, `list_files`, `search_files`) resolve paths (including symlinks) and reject any access outside the current directory and its recursive subdirectories.
  - `run_command` executes with `cwd` locked to the workspace root and rejects commands containing parent traversal (`..`), home shortcuts (`~`), or paths outside the workspace.
- **Approval modes**:
  - `auto`: Automatically approves all tool calls and commands within the workspace.
  - `accept-edits`: Automatically approves file reads, while prompting for confirmation before writing, editing, or deleting files and running shell commands.
  - `ask`: Prompts before any file mutation, deletion, or shell command (reads are auto-approved).

## Installation

```bash
pip install -e .
```

Or run directly without installing:

```bash
PYTHONPATH=src python -m coding_agent
```

## Usage

Start LM Studio, load a tool-capable model, and enable the Local Server (default port `1234`).

### Interactive REPL

```bash
coding-agent --mode accept-edits
```

Inside the REPL, you can switch modes or models at any time (the active model and mode are shown in the bottom-right corner of the terminal):
- `/mode auto` — switch to auto mode
- `/mode accept-edits` — switch to accept-edits mode
- `/mode ask` — switch to ask mode
- `/model` — list available models on the LM Studio server and pick one interactively
- `/model <number|model-id>` — switch directly to a model by list number or ID
- `/clear` — reset conversation history
- `/help` — show available commands
- `/exit` — quit

### One-shot mode

```bash
coding-agent --mode auto --prompt "Create a hello.py script and run it"
```

### Options

- `--base-url` (env: `LM_STUDIO_BASE_URL`, default: `http://localhost:1234/v1`)
- `--model` (env: `LM_STUDIO_MODEL`, default: auto-detected from `/v1/models` or `local-model`)
- `--mode` (`auto`, `accept-edits`, `ask`, default: `accept-edits`)
- `--workspace` (default: current working directory `.`)
- `--max-turns` (default: `20`)

## Running Tests

```bash
python -m unittest discover -s tests -t . -v
```
