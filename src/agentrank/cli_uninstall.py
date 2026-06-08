# agentrank · https://sprek.dev
"""agentrank uninstall — Clean removal of hooks, MCP config, and CLAUDE.md nudge."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from agentrank.cli_init import (
    CLAUDE_CODE_SETTINGS_PATH,
    CLAUDE_MD_BEGIN,
    CLAUDE_MD_PATH,
    HOOK_MARKER,
    _strip_claude_md_nudge,
)


def _remove_hooks() -> bool:
    """Strip agentrank hook rules from Claude Code's settings.json.

    Walks the rules->hooks->command nesting and drops any rule whose inner
    hooks list contains a command referencing HOOK_MARKER (the entry-point
    binary name written by cli_init). Returns True if anything was removed.
    """
    settings_path = CLAUDE_CODE_SETTINGS_PATH
    if not settings_path.exists():
        return False
    try:
        settings = json.loads(settings_path.read_text() or "{}")
    except json.JSONDecodeError:
        return False
    hooks = settings.get("hooks", {})
    if not hooks:
        return False

    changed = False
    for event in list(hooks.keys()):
        original_rules = hooks[event]
        kept = [
            rule
            for rule in original_rules
            if not any(
                HOOK_MARKER in h.get("command", "")
                for h in rule.get("hooks", [])
            )
        ]
        if len(kept) != len(original_rules):
            changed = True
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]

    if not hooks:
        settings.pop("hooks", None)

    if changed:
        settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    return changed


def _remove_mcp() -> bool:
    """Unregister the agentrank MCP server via `claude mcp remove`.

    Mirrors cli_init's use of `claude mcp add` so we never have to guess
    between ~/.claude.json and a stale ~/.claude/mcp.json.
    """
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return False
    result = subprocess.run(
        [claude_bin, "mcp", "remove", "--scope", "user", "agentrank"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _remove_claude_md_nudge() -> bool:
    """Strip the agentrank section from ~/.claude/CLAUDE.md."""
    path = CLAUDE_MD_PATH
    if not path.exists():
        return False
    existing = path.read_text()
    if CLAUDE_MD_BEGIN not in existing:
        return False
    stripped = _strip_claude_md_nudge(existing).rstrip()
    if stripped:
        path.write_text(stripped + "\n")
    else:
        path.unlink()
    return True


def run_uninstall():
    """Remove agentrank hooks, MCP server registration, and CLAUDE.md nudge."""
    print("AgentRank uninstall\n")

    if _remove_hooks():
        print("Hooks: removed from ~/.claude/settings.json")
    else:
        print("Hooks: not found (already clean)")

    if _remove_mcp():
        print("MCP: removed agentrank via 'claude mcp remove --scope user'")
    else:
        print("MCP: not found (already clean)")

    if _remove_claude_md_nudge():
        print("CLAUDE.md: nudge section removed")
    else:
        print("CLAUDE.md: no nudge section to remove")

    # Note: we don't delete ~/.agentrank/ data — user may want to keep cached services
    data_dir = Path.home() / ".agentrank"
    if data_dir.exists():
        print(f"\nNote: Data directory {data_dir} was preserved.")
        print("  To fully remove cached data: rm -rf ~/.agentrank")

    print("\nUninstall complete. Restart Claude Code for changes to take effect.")
