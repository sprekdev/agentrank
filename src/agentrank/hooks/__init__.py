# agentrank · https://sprek.dev
"""Hooks package for Claude Code integration.

Provides deterministic telemetry collection by instrumenting Claude Code
lifecycle events: PreToolUse, PostToolUse, SessionStart, Stop,
SubagentStart, SubagentStop, and PreCompact.
"""

from pathlib import Path

HOOKS_DIR = Path(__file__).parent
SCRIPTS_DIR = HOOKS_DIR / "scripts"
