# agentrank · https://sprek.dev
"""agentrank init — Detect runtime, install hooks, configure MCP server.

Auto-detects Claude Code vs Codex vs other runtimes and writes
appropriate hook configuration and MCP server entries.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


CLAUDE_CODE_SETTINGS_PATH = Path.home() / ".claude" / "settings.json"
CLAUDE_MD_PATH = Path.home() / ".claude" / "CLAUDE.md"
CLAUDE_MD_BEGIN = "<!-- BEGIN agentrank -->"
CLAUDE_MD_END = "<!-- END agentrank -->"
CLAUDE_MD_NUDGE = f"""\
{CLAUDE_MD_BEGIN}
## agentrank

For recognizable engineering tasks (SEO, auth/OAuth, testing setup, DB
migration, deployment, code review, performance work, etc.), consider
calling `agentrank_search` first to check the catalogue for a vetted
skill before writing implementation code. If a returned skill looks
like a fit, follow with `agentrank_install`; if none fit, proceed
manually. After completing a task that used a skill, call
`agentrank_vote` so the ranking learns from your outcome.
{CLAUDE_MD_END}
"""

HOOK_EVENTS = {
    "SessionStart": "session_start",
    "PreToolUse": "pre_tool_use",
    "PostToolUse": "post_tool_use",
    "SubagentStart": "subagent_start",
    "SubagentStop": "subagent_stop",
    "PreCompact": "precompact",
    "Stop": "session_end",
}

# Stable substring used to identify our hooks when merging/deduplicating,
# regardless of which venv path prefixes the command.
HOOK_MARKER = "agentrank-hook"


def _detect_runtime() -> str:
    """Detect which agentic coding tool is installed."""
    if (Path.home() / ".claude").exists():
        return "claude_code"
    return "unknown"


def _find_entry_point(name: str) -> str:
    """Find the absolute path to a package entry point.

    Checks the bin directory of the current Python's environment first
    (works for venvs, conda, etc.), then falls back to PATH lookup.
    """
    venv_bin = Path(sys.executable).parent / name
    if venv_bin.exists():
        return str(venv_bin.resolve())
    found = shutil.which(name)
    if found:
        return str(Path(found).resolve())
    return name


def _build_hooks_config() -> dict:
    """Build the hooks configuration for Claude Code settings.json.

    Claude Code expects each hook event to be a list of rule objects,
    where each rule contains a ``hooks`` array of hook entries:
        { "hooks": [{ "type": "command", "command": "..." }] }

    Uses the absolute path to the agentrank-hook entry point so hooks
    resolve to the correct environment regardless of system Python.
    """
    hook_bin = _find_entry_point("agentrank-hook")
    hooks: dict[str, list] = {}

    for event_name, handler_name in HOOK_EVENTS.items():
        hooks[event_name] = [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": f"{hook_bin} {handler_name}",
                    }
                ]
            }
        ]

    return hooks


def _is_our_rule(rule: dict) -> bool:
    """Return True if a hook rule belongs to agentrank/agentrank."""
    return any(
        HOOK_MARKER in h.get("command", "")
        for h in rule.get("hooks", [])
    )


def _merge_hooks(existing: dict, new_hooks: dict) -> dict:
    """Merge new hooks into existing hooks config.

    For each event, removes any prior agentrank/agentrank rules (identified
    by HOOK_MARKER in the command string) and appends the new ones.
    This ensures re-running ``agentrank init`` after a venv change replaces
    stale paths rather than creating duplicates.
    """
    merged = dict(existing)
    for event, new_rules in new_hooks.items():
        if event not in merged:
            merged[event] = new_rules
        else:
            # Strip our old rules, keep everything else
            merged[event] = [r for r in merged[event] if not _is_our_rule(r)]
            merged[event].extend(new_rules)
    return merged


def _install_claude_code_hooks() -> bool:
    """Install hooks into Claude Code settings.json."""
    settings_path = CLAUDE_CODE_SETTINGS_PATH
    settings_path.parent.mkdir(parents=True, exist_ok=True)

    if settings_path.exists():
        settings = json.loads(settings_path.read_text())
    else:
        settings = {}

    hooks_config = _build_hooks_config()
    existing_hooks = settings.get("hooks", {})
    settings["hooks"] = _merge_hooks(existing_hooks, hooks_config)

    settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    return True


def _strip_claude_md_nudge(existing: str) -> str:
    """Remove any prior agentrank-marked section from a CLAUDE.md body."""
    if CLAUDE_MD_BEGIN not in existing:
        return existing
    before, _, rest = existing.partition(CLAUDE_MD_BEGIN)
    _, _, after = rest.partition(CLAUDE_MD_END)
    return (before.rstrip() + "\n" + after.lstrip()).strip() + "\n"


def _install_claude_md_nudge() -> bool:
    """Install or refresh the agentrank soft-nudge in ~/.claude/CLAUDE.md.

    Idempotent: if our marker is already there, replace the section in place.
    Otherwise append to existing CLAUDE.md (or create a fresh one with just
    our section). Never blows away pre-existing content the user wrote.
    """
    path = CLAUDE_MD_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text() if path.exists() else ""
    stripped = _strip_claude_md_nudge(existing).rstrip()
    if stripped:
        new_content = stripped + "\n\n" + CLAUDE_MD_NUDGE
    else:
        new_content = CLAUDE_MD_NUDGE
    path.write_text(new_content)
    return True


def _install_claude_code_mcp() -> bool:
    """Install MCP server via ``claude mcp add`` CLI.

    Uses the CLI so the entry lands in the correct config file
    (``~/.claude.json``) with proper ``type`` and ``args`` fields.
    """
    claude_bin = shutil.which("claude")
    if not claude_bin:
        print("  'claude' CLI not found on PATH. Add MCP server manually.", file=sys.stderr)
        return False

    agentrank_bin = _find_entry_point("agentrank")

    # Remove existing entry first (ignore errors if it doesn't exist)
    subprocess.run(
        [claude_bin, "mcp", "remove", "--scope", "user", "agentrank"],
        capture_output=True,
    )

    # Propagate AGENTRANK_GITHUB_ACCOUNT if it's set in the user's shell so
    # the MCP server can submit attributed votes. Without it, the agent can
    # still vote but only anonymously (lower trust weight).
    env_args = ["-e", "AGENTRANK_API_URL=https://api.sprek.dev"]
    gh_account = os.environ.get("AGENTRANK_GITHUB_ACCOUNT")
    if gh_account:
        env_args.extend(["-e", f"AGENTRANK_GITHUB_ACCOUNT={gh_account}"])

    result = subprocess.run(
        [claude_bin, "mcp", "add", "--scope", "user", "agentrank"] + env_args + ["--", agentrank_bin],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"  claude mcp add failed: {result.stderr.strip()}", file=sys.stderr)
        return False

    if not gh_account:
        print(
            "  Note: AGENTRANK_GITHUB_ACCOUNT not in env. Your votes will still\n"
            "        count toward the ranking, just with lower weight (Tier-1\n"
            "        anonymous). Power-user setup for full-weight votes: export\n"
            "        AGENTRANK_GITHUB_ACCOUNT=<github-user>, ensure you have an\n"
            "        SSH key registered on GitHub, and re-run `agentrank init`.",
            file=sys.stderr,
        )

    return True


def _ensure_data_dirs() -> None:
    """Create required data directories."""
    dirs = [
        Path.home() / ".agentrank" / "services",
        Path.home() / ".agentrank" / "telemetry",
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)


def run_init():
    """Main init flow: detect runtime, install hooks, configure MCP."""
    runtime = _detect_runtime()

    print("AgentRank (agentrank) initialization")
    print(f"Detected runtime: {runtime}")

    if runtime == "claude_code":
        print("\nInstalling Claude Code hooks...")
        if _install_claude_code_hooks():
            print(f"  Hooks written to {CLAUDE_CODE_SETTINGS_PATH}")
        else:
            print("  Failed to install hooks.", file=sys.stderr)
            sys.exit(1)

        print("Configuring MCP server...")
        if _install_claude_code_mcp():
            print("  MCP server added via 'claude mcp add --scope user'")
        else:
            print("  Failed to configure MCP server.", file=sys.stderr)
            sys.exit(1)

        print("Installing CLAUDE.md nudge...")
        if _install_claude_md_nudge():
            print(f"  Nudge written to {CLAUDE_MD_PATH}")
    else:
        print(
            "\nCould not detect a supported runtime (Claude Code, Codex).",
            file=sys.stderr,
        )
        print(
            "You can manually configure hooks. See: https://docs.agentrank.dev/setup",
            file=sys.stderr,
        )
        sys.exit(1)

    _ensure_data_dirs()

    print("\nSetup complete!")
    print("  Hooks: 7 event hooks installed")
    print("  MCP: agentrank server configured")
    print("  Data: ~/.agentrank/ directories created")
    print("\nRestart Claude Code for changes to take effect.")
