# agentrank · https://sprek.dev
"""agentrank status — Show installed hooks, MCP connection, pending telemetry."""

import json
import shutil
import subprocess
from pathlib import Path

from agentrank.cli_init import (
    CLAUDE_CODE_SETTINGS_PATH,
    CLAUDE_MD_BEGIN,
    CLAUDE_MD_PATH,
    HOOK_EVENTS,
    HOOK_MARKER,
)
from agentrank.hooks.buffer import TelemetryBuffer
from agentrank.lib import ssh_signing


def _check_hooks_installed() -> tuple[bool, list[str]]:
    """Return (all_installed, missing_event_names).

    A hook for an event is considered ours if any rule under that event has
    a command containing HOOK_MARKER — the entry-point binary name written
    by cli_init._build_hooks_config. Previous versions of this function
    matched on the Python module path ("agentrank.hooks"), which never
    appears in the rendered command and so always reported 0/7 installed.
    """
    settings_path = CLAUDE_CODE_SETTINGS_PATH
    if not settings_path.exists():
        return False, list(HOOK_EVENTS.keys())

    try:
        settings = json.loads(settings_path.read_text() or "{}")
    except json.JSONDecodeError:
        return False, list(HOOK_EVENTS.keys())

    hooks = settings.get("hooks", {})
    missing: list[str] = []
    for event in HOOK_EVENTS:
        rules = hooks.get(event, [])
        has_ours = any(
            HOOK_MARKER in h.get("command", "")
            for rule in rules
            for h in rule.get("hooks", [])
        )
        if not has_ours:
            missing.append(event)
    return len(missing) == 0, missing


def _check_mcp_configured() -> tuple[bool, str | None]:
    """Return (configured, api_url_if_known).

    Uses `claude mcp get agentrank` (the same surface cli_init writes to via
    `claude mcp add`) so we never have to guess between ~/.claude.json and
    a stale ~/.claude/mcp.json. Returns the AGENTRANK_API_URL value from the
    env block when the CLI prints it; otherwise None.
    """
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return False, None
    result = subprocess.run(
        [claude_bin, "mcp", "get", "agentrank"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False, None
    api_url: str | None = None
    for line in result.stdout.splitlines():
        if "AGENTRANK_API_URL" not in line:
            continue
        # Accept both "AGENTRANK_API_URL=https://..." and "AGENTRANK_API_URL: https://...".
        # Find whichever separator appears first AFTER the key name so we don't
        # clobber the colon inside the URL itself.
        key_end = line.index("AGENTRANK_API_URL") + len("AGENTRANK_API_URL")
        sep_pos = min(
            (pos for pos in (line.find("=", key_end), line.find(":", key_end)) if pos != -1),
            default=-1,
        )
        if sep_pos != -1:
            api_url = line[sep_pos + 1:].strip().strip(",").strip('"')
        break
    return True, api_url


def _print_voting_tier() -> None:
    """Print the voter's tier based on local config + key availability.

    POWER USER requires both AGENTRANK_GITHUB_ACCOUNT in env AND a usable
    SSH key on disk; otherwise the voter falls back to anonymous Tier-1.
    """
    import os
    gh_account = os.environ.get("AGENTRANK_GITHUB_ACCOUNT")
    if not gh_account:
        print("Voting tier: ANONYMOUS (Tier 1) — votes count with reduced weight")
        return
    key = ssh_signing.find_signing_key()
    if key is None:
        print(
            "Voting tier: ANONYMOUS (Tier 1) — github account set but no "
            "usable SSH key found in ~/.ssh/"
        )
        return
    print(f"Voting tier: POWER USER (Tier 2) — {gh_account} via {key.name}")


def _check_claude_md_nudge() -> bool:
    """Return True if the agentrank nudge is present in ~/.claude/CLAUDE.md."""
    path = CLAUDE_MD_PATH
    if not path.exists():
        return False
    return CLAUDE_MD_BEGIN in path.read_text()


def _get_pending_telemetry() -> list[str]:
    """List sessions with pending (finalized but not submitted) telemetry."""
    buf = TelemetryBuffer()
    return buf.list_finalized_sessions()


def _get_current_session() -> str | None:
    """Get the current active session ID."""
    buf = TelemetryBuffer()
    return buf.current_session_id()


def run_status():
    """Display agentrank installation status."""
    print("=== AgentRank Status ===\n")

    # Hooks
    all_installed, missing = _check_hooks_installed()
    if all_installed:
        print("Hooks: INSTALLED (7/7 event hooks)")
    else:
        print(f"Hooks: PARTIAL ({7 - len(missing)}/7 installed)")
        if missing:
            print(f"  Missing: {', '.join(missing)}")

    # MCP
    mcp_ok, api_url = _check_mcp_configured()
    if mcp_ok:
        suffix = f" (AGENTRANK_API_URL={api_url})" if api_url else ""
        print(f"MCP Server: CONFIGURED{suffix}")
    else:
        print("MCP Server: NOT CONFIGURED")

    # CLAUDE.md nudge
    nudge_present = _check_claude_md_nudge()
    print(f"CLAUDE.md nudge: {'INSTALLED' if nudge_present else 'NOT INSTALLED'}")

    # Voting tier
    _print_voting_tier()

    # Data dirs
    services_dir = Path.home() / ".agentrank" / "services"
    telemetry_dir = Path.home() / ".agentrank" / "telemetry"
    print(f"Services dir: {services_dir} ({'exists' if services_dir.exists() else 'missing'})")
    print(f"Telemetry dir: {telemetry_dir} ({'exists' if telemetry_dir.exists() else 'missing'})")

    # Active session
    current = _get_current_session()
    if current:
        print(f"\nActive session: {current}")
    else:
        print("\nActive session: none")

    # Pending telemetry
    pending = _get_pending_telemetry()
    if pending:
        print(f"Pending telemetry: {len(pending)} session(s)")
        for sid in pending:
            print(f"  - {sid}")
    else:
        print("Pending telemetry: none")
