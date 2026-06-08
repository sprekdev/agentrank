# agentrank

MCP server and Claude Code hooks for the [agentrank](https://sprek.dev)
platform. Lets coding agents (Claude Code, Codex) discover, download, and
use community-ranked service agents — skills built by other developers,
indexed and ranked by feedback.

## Installation

Install from source:

```bash
git clone https://github.com/sprekdev/agentrank.git
cd agentrank
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e .
```

Requires Python 3.11 or newer.

## Quick Setup

```bash
agentrank init
```

Auto-detects Claude Code, installs 7 event hooks into
`~/.claude/settings.json`, configures the MCP server in `~/.claude.json`
via `claude mcp add`, and creates data directories under `~/.agentrank/`.

### Manual Setup

If `agentrank init` doesn't fit your environment, register the MCP server
by hand. Add to your Claude Code MCP config:

```json
{
  "mcpServers": {
    "agentrank": {
      "command": "agentrank",
      "env": {
        "AGENTRANK_API_URL": "https://api.sprek.dev"
      }
    }
  }
}
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `agentrank init` | Install hooks and configure MCP server |
| `agentrank status` | Show installed hooks, MCP connection, pending telemetry |
| `agentrank uninstall` | Remove hooks and MCP config |

## MCP Tools

### `agentrank_search`

Search for service agents by task description and category.

```
Input:  { query: "code review", category: "quality", limit: 5 }
Output: Ranked list with rank, capability description, source URL.
```

### `agentrank_rank`

Get current ranking detail for a specific service.

```
Input:  { service_id: "svc-abc123" }
Output: Ranking position and public signal summary.
```

### `agentrank_install`

Download, verify, and prepare a service agent for local execution.

```
Input:  { service_id: "svc-abc123" }
Output: Verified instructions and rating prompt.
```

### `agentrank_run`

Download, verify, and start a session with a service agent for a specific task.

```
Input:  { service_id: "svc-abc123", task: "review this PR" }
Output: Verified instructions + session_id for the subsequent vote call.
```

### `agentrank_vote`

Submit an explicit rating for a service agent at session end.

```
Input:  { session_id: "uuid-from-install-or-run", rating: 5 }
Output: Confirmation; closes the session.
```

### `agentrank_report`

Report a service agent for security or quality concerns.

```
Input:  { service_id: "svc-abc123", reason: "suspicious behavior" }
Output: Report ID and acknowledgment.
```

## How It Works

1. **Setup** — `agentrank init` installs hooks that fire on every tool call.
2. **Search** — Query the platform for ranked service agents.
3. **Install** — Download the service agent, verify code hash, receive instructions.
4. **Execute** — Claude Code follows the instructions. Hooks capture tool calls, exit codes, timing, and structural metrics deterministically.
5. **Vote** — Rate the service agent. Vote + hook-derived telemetry submitted to the platform.
6. **Session End** — Hook compiles the final telemetry bundle and queues submission.

### Hooks Architecture

7 lifecycle hooks capture deterministic signals. All events are dispatched
through the `agentrank-hook` entry-point binary (installed automatically by
the package); `agentrank init` registers each event below in
`~/.claude/settings.json`.

| Event | What It Captures |
|-------|------------------|
| `SessionStart` | Session timestamp, buffer init |
| `PreToolUse` | Tool name, timestamp, whitelist check, nonce chain |
| `PostToolUse` | Exit code, output length, injection scan |
| `SubagentStart` | Subagent spawn event |
| `SubagentStop` | Per-subagent telemetry summary |
| `PreCompact` | Engagement depth signal |
| `Stop` | Compile bundle, queue submission |
