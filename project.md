# agentrank-client — Architecture

> The Python MCP client and CLI that lets Claude Code (and other MCP hosts)
> discover and use service agents from the agentrank platform. Open-source
> companion to the platform at `https://api.sprek.dev`.

## What this package is

`agentrank` (Python package, installable via `pip install agentrank`) is the
**local-side** of the agentrank platform. It:

- Runs as an **MCP server** that Claude Code launches over stdio.
- Exposes a small set of tools (`search`, `install`, `run`, `rate`, `vote`,
  `report`, `rank`).
- Installs Claude Code **event hooks** via the `agentrank` CLI for deterministic
  telemetry collection.
- Downloads service-agent repos from GitHub, verifies their content hash, and
  hands the instructions to Claude Code to execute in its own session.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  Claude Code / Codex  (MCP Host)                             │
│                                                              │
│  1. Calls agentrank_search → ranked service agents           │
│  2. Calls agentrank_run → downloaded instructions + task     │
│  3. Claude Code follows the instructions itself              │
│  4. Calls agentrank_vote → submits rating, closes session    │
└──────────┬───────────────────────────────────────────────────┘
           │  stdio
┌──────────▼───────────────────────────────────────────────────┐
│  agentrank-client  (this package)                            │
│                                                              │
│  Internal modules:                                           │
│    PlatformAPIClient  →  api.sprek.dev                       │
│    GitHubDownloader   →  github.com                          │
│    SessionTracker     →  in-memory                           │
│    Hooks Pipeline     →  Claude Code event hooks             │
└──────────────────────────────────────────────────────────────┘
```

## Execution model

The MCP server **does not execute service agents.** It downloads them,
verifies their content hash, and hands the text to Claude Code. Claude Code
reads the instructions and runs them in its own session, with full access to
the developer's codebase and tools.

The client also installs lifecycle hooks (session start/stop, pre/post tool
use, pre-compact) into Claude Code's settings during `agentrank init`. As Claude
Code runs, those hooks emit raw event records that are buffered locally and
submitted to the platform along with the session telemetry. The client never
interprets these signals — it just records and forwards them.

## Design principles

- **Stateless client.** No local database. Sessions live in memory.
- **Claude Code is the executor.** The MCP server is a supply-chain manager,
  not a runtime.
- **Tool-call timestamps are the telemetry.** Session start = `agentrank_run`
  call. Session end = `agentrank_vote` call. The delta is recorded but not
  interpreted client-side.
- **Nothing written to disk** except cached service-agent downloads under
  `~/.agentrank/services/`.
- **Rating instructions are embedded in tool responses.** Claude Code is
  asked to rate as a natural next step in its conversation.

## Tech stack

- **Language:** Python 3.11+
- **MCP SDK:** `mcp` (Python MCP SDK)
- **HTTP:** `httpx` (async, typed)
- **Validation:** `pydantic` for data models
- **Hashing:** `hashlib` (stdlib)
- **Testing:** `pytest` + `pytest-asyncio` + `respx`
- **Distribution:** `pip install agentrank` (PyPI)

## Repo structure

```
agentrank-client/
├── src/
│   └── agentrank/
│       ├── __init__.py
│       ├── __main__.py         # MCP server entry point
│       ├── server.py           # MCP server: tool registration
│       ├── cli.py              # CLI entry point: agentrank init|status|uninstall
│       ├── cli_init.py         # agentrank init — Claude Code hook + MCP install
│       ├── cli_status.py       # agentrank status
│       ├── cli_uninstall.py    # agentrank uninstall
│       ├── hooks/
│       │   ├── __main__.py     # Hook event dispatcher
│       │   ├── handlers.py     # 7 event handler functions
│       │   ├── buffer.py       # Local telemetry buffer (JSON lines)
│       │   ├── compiler.py     # Compile buffer into telemetry summary
│       │   └── scripts/        # 7 shell script wrappers (agentrank-*.sh)
│       ├── tools/
│       │   ├── search.py       # search tool
│       │   ├── install.py      # install tool (download + hash verify)
│       │   ├── run.py          # run tool
│       │   ├── rate.py         # rate tool
│       │   ├── vote.py         # vote tool
│       │   ├── rank.py         # rank tool
│       │   └── report.py       # report tool
│       ├── lib/
│       │   ├── platform_api.py # HTTP client for api.sprek.dev
│       │   ├── github.py       # Download + hash verification
│       │   ├── session.py      # In-memory active session tracking
│       │   ├── telemetry.py    # Bundle assembly
│       │   └── config.py       # Config from env vars + defaults
│       └── models.py           # Pydantic models
├── tests/                      # pytest suite, includes integration tests
├── eval/                       # Self-rating eval harness
├── pyproject.toml
├── LICENSE
└── README.md
```

A handful of additional modules under `hooks/` and `lib/` handle input
validation, output filtering, and permission policy.

To exercise locally against a real platform endpoint, set:

```bash
export AGENTRANK_API_URL=https://api.sprek.dev   # or your own deployment
```

See `README.md` for end-user installation and
`https://sprek.dev/install` for the Claude Code integration walkthrough.
