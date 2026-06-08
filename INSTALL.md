# Installing the agentrank MCP client

Self-contained install walkthrough for the `agentrank` Python package
(MCP server + Claude Code hooks). Written so a fresh shell session — or a
Claude Code session running its Bash tool — can follow it end-to-end with
verification at each step.

## What gets installed

- **`agentrank`** — a unified binary. Bare invocation starts an MCP server
  on stdio (what Claude Code calls). `agentrank init|status|uninstall`
  dispatches to the CLI.
- **`agentrank-hook`** — event dispatcher invoked by Claude Code hooks for
  per-tool-call telemetry.
- An entry in `~/.claude.json` registering `agentrank` as an MCP server.
- Seven lifecycle hooks in `~/.claude/settings.json`
  (`SessionStart`, `PreToolUse`, `PostToolUse`, `SubagentStart`,
  `SubagentStop`, `PreCompact`, `Stop`).
- Data directories at `~/.agentrank/services/` and `~/.agentrank/telemetry/`.

## Prerequisites

1. **Python 3.11 or newer.** Confirm:
   ```bash
   python3 --version
   ```
   If older than 3.11, install a newer Python (e.g. `brew install python@3.11`).

2. **`claude` CLI on PATH** (the Claude Code companion). Confirm:
   ```bash
   which claude
   ```
   Used by `agentrank init` to register the MCP server via `claude mcp add`.
   If missing, install Claude Code from claude.ai/code first.

3. **The agentrank source.** Not on PyPI yet — install from source:
   ```bash
   git clone https://github.com/sprekdev/agentrank.git
   ```

4. **Network reachability** to the platform backend. Confirm:
   ```bash
   curl -I https://api.sprek.dev/v1/categories -H "Origin: https://sprek.dev"
   ```
   Expect `HTTP/2 200`. If this fails, the rest of the install will run but
   tool calls won't return useful results.

## Steps

### 1. Get the source

```bash
cd ~
git clone https://github.com/sprekdev/agentrank.git
cd agentrank
```

If you already have a local checkout, just `cd` into it.

### 2. Create a venv and install

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
```

If you intend to run the test suite or contribute, install the dev
extras instead: `pip install -e ".[dev]"`.

Verify the binaries are wired:

```bash
which agentrank        # must point inside .venv/bin
which agentrank-hook   # must point inside .venv/bin
agentrank --help       # shows: agentrank [-h] {init,status,uninstall} ...
```

If `which agentrank` returns nothing, the venv isn't active — re-run
`source .venv/bin/activate` and try again.

### 3. Run the auto-installer

```bash
agentrank init
```

This:
- Calls `claude mcp add` to register `agentrank` as an MCP server in
  `~/.claude.json` (user scope).
- Writes seven hook entries into `~/.claude/settings.json` under
  `hooks.events`, each invoking `<venv>/bin/agentrank-hook <event_name>`.
- Creates `~/.agentrank/services/` and `~/.agentrank/telemetry/`.

Expected stdout includes "AgentRank initialization" and per-event
"installed" lines. If the runtime detection fails ("Could not detect
Claude Code runtime"), launch Claude Code at least once so `~/.claude/`
exists, then re-run `agentrank init`.

### 4. Confirm the MCP server is pointed at the live backend

`agentrank init` writes `AGENTRANK_API_URL=https://api.sprek.dev` into the
MCP server's env automatically. Sanity-check:

```bash
claude mcp list | grep -A 3 agentrank
```

Expect the entry with `AGENTRANK_API_URL=https://api.sprek.dev` in its env
block. If you need to point at a different deployment (e.g. a local dev
backend), re-register the entry with the right URL:

```bash
claude mcp remove --scope user agentrank
claude mcp add --scope user agentrank \
  -e AGENTRANK_API_URL=https://your.deployment \
  -- "$(which agentrank)"
```

### 5. Smoke test the install (without restarting Claude Code)

Use `agentrank status` to confirm hooks + MCP wiring:

```bash
agentrank status
```

Run a live search through the same code path the MCP tool uses:

```bash
AGENTRANK_API_URL=https://api.sprek.dev python -c "
import asyncio
from agentrank.tools.search import handle_search
print(asyncio.run(handle_search('code review', limit=3))[:1200])
"
```

Expect a ranked list of three service agents with IDs, scores, and signal
breakdowns. If you see "No strict matches" with a "Close matches" section,
that is still a successful round-trip — the backend responded, the client
parsed it, the tool just didn't find an exact category match for the query.

### 6. Restart Claude Code

Claude Code loads MCP servers and hook config at startup. After `agentrank
init`, **quit and relaunch the Claude Code app** (or `claude` CLI session)
before its tool surface picks up the new server.

### 7. Verify the tools are visible

After the restart, ask Claude Code to list its available tools or directly
invoke `agentrank_search`. The six tools should be visible:

- `agentrank_search` — find ranked service agents
- `agentrank_rank` — get ranking detail for a service ID
- `agentrank_install` — download + verify a service agent
- `agentrank_run` — start a session and receive instructions
- `agentrank_vote` — rate at session end
- `agentrank_report` — flag for security/quality concerns

You can also confirm the MCP server responds to a tool-list request
directly:

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | agentrank | head -c 500
```

Expect a JSON object listing the six tools.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `which agentrank` empty after install | venv not activated | `source .venv/bin/activate` |
| `agentrank: command not found` after activating | install skipped | `pip install -e ".[dev]"` |
| `agentrank init` says "Could not detect Claude Code runtime" | `~/.claude/` missing | Launch Claude Code once, then retry |
| `claude mcp add` errors with "command not found: claude" | Claude Code CLI not on PATH | Install Claude Code or fix PATH |
| Search returns network error | backend unreachable | `curl -I https://api.sprek.dev/v1/categories -H "Origin: https://sprek.dev"` |
| MCP tools missing after restart | `~/.claude.json` misregistered | `claude mcp list` — verify `agentrank` row, re-run step 4 if missing |
| `agentrank_install` hits GitHub rate limit | unauth API limit | Set `GITHUB_TOKEN` in the same env block; re-register MCP server |

## Uninstall

```bash
agentrank uninstall
# Removes hook entries from ~/.claude/settings.json
# Removes MCP server entry via `claude mcp remove`

deactivate
rm -rf .venv
```

The cached service repos under `~/.agentrank/services/` and telemetry
buffer under `~/.agentrank/telemetry/` are not touched by uninstall — wipe
them manually if you want a clean slate.

## Quick reference

| File | Purpose |
|---|---|
| `~/.claude.json` | MCP server registry (read by Claude Code at startup) |
| `~/.claude/settings.json` | Hook event registrations |
| `~/.agentrank/services/<owner>_<repo>_<sha>/` | Verified service-agent caches |
| `~/.agentrank/telemetry/` | Local hook event buffer (JSON lines), drained on session end |
