# agentrank · https://sprek.dev
"""Category-based tool whitelist enforcement.

Each service agent category has a declared set of allowed tools.
The PreToolUse hook cross-references every tool call against the
active category's whitelist. Violations are denied before execution
and logged.
"""

from typing import Any

# Per-category tool whitelists
# Keys are category names from the platform, values are sets of allowed tool names
CATEGORY_WHITELISTS: dict[str, set[str]] = {
    "code_review": {
        "Read", "Grep", "Glob", "Bash",
    },
    "code_generation": {
        "Read", "Grep", "Glob", "Write", "Edit", "Bash", "NotebookEdit",
    },
    "testing": {
        "Read", "Grep", "Glob", "Write", "Edit", "Bash",
    },
    "research": {
        "Read", "Grep", "Glob", "Bash", "WebFetch", "WebSearch",
    },
    "documentation": {
        "Read", "Grep", "Glob", "Write", "Edit",
    },
    "refactoring": {
        "Read", "Grep", "Glob", "Write", "Edit", "Bash",
    },
    "debugging": {
        "Read", "Grep", "Glob", "Write", "Edit", "Bash",
    },
}

# Tools that are always allowed regardless of category
ALWAYS_ALLOWED = {
    "Read", "Grep", "Glob",  # Observation tools never denied
}

# Currently active category (set when a service agent is installed)
_active_category: str | None = None
_enforcement_enabled: bool = False


def set_active_category(category: str | None) -> None:
    """Set the active service agent category for whitelist enforcement."""
    global _active_category
    _active_category = category


def set_enforcement(enabled: bool) -> None:
    """Enable or disable whitelist enforcement."""
    global _enforcement_enabled
    _enforcement_enabled = enabled


def get_active_category() -> str | None:
    return _active_category


def is_enforcement_enabled() -> bool:
    return _enforcement_enabled


def check_tool_allowed(tool_name: str) -> tuple[bool, str | None]:
    """Check if a tool call is allowed under the active category whitelist.

    Returns (allowed, reason). If not allowed, reason explains why.
    """
    if not _enforcement_enabled or _active_category is None:
        return (True, None)

    if tool_name in ALWAYS_ALLOWED:
        return (True, None)

    whitelist = CATEGORY_WHITELISTS.get(_active_category)
    if whitelist is None:
        # Unknown category, allow by default
        return (True, None)

    if tool_name in whitelist:
        return (True, None)

    return (
        False,
        f"Tool '{tool_name}' is not in the whitelist for category "
        f"'{_active_category}'. Allowed tools: {sorted(whitelist)}",
    )


def enforce_pre_tool_use(data: dict[str, Any]) -> dict[str, Any] | None:
    """Check a PreToolUse event against the whitelist.

    Returns a hook response dict to block the call, or None to allow.
    """
    tool_name = data.get("tool_name", "")
    allowed, reason = check_tool_allowed(tool_name)

    if not allowed:
        return {
            "decision": "block",
            "reason": reason,
        }

    return None
