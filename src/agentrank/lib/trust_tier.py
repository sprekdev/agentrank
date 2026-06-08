# agentrank · https://sprek.dev
"""Trust tier to permission mode mapper.

Maps platform trust tiers to Claude Code permission mode recommendations.

Tier 1 (Trusted): auto-allow most tools, minimal confirmation
Tier 2 (Standard): allow reads, confirm writes and system commands
Tier 3 (Untrusted): confirm all tool calls, strict whitelist
"""

from typing import Literal

TrustTier = Literal[1, 2, 3]


TIER_DESCRIPTIONS = {
    1: "Trusted — auto-allow most tools",
    2: "Standard — allow reads, confirm writes",
    3: "Untrusted — confirm all tool calls",
}

# Permission settings per tier
TIER_PERMISSIONS: dict[int, dict] = {
    1: {
        "auto_allow": {"Read", "Grep", "Glob", "Write", "Edit", "Bash", "NotebookEdit"},
        "confirm": set(),
        "deny": set(),
        "recommended_mode": "default",
    },
    2: {
        "auto_allow": {"Read", "Grep", "Glob"},
        "confirm": {"Write", "Edit", "Bash", "NotebookEdit"},
        "deny": set(),
        "recommended_mode": "cautious",
    },
    3: {
        "auto_allow": {"Read", "Grep", "Glob"},
        "confirm": {"Write", "Edit", "NotebookEdit"},
        "deny": {"Bash"},
        "recommended_mode": "strict",
    },
}


def get_recommended_mode(tier: TrustTier) -> str:
    """Get the recommended Claude Code permission mode for a trust tier."""
    return TIER_PERMISSIONS.get(tier, TIER_PERMISSIONS[3])["recommended_mode"]


def get_tier_description(tier: TrustTier) -> str:
    """Get a human-readable description of a trust tier."""
    return TIER_DESCRIPTIONS.get(tier, f"Unknown tier {tier}")


def get_tier_permissions(tier: TrustTier) -> dict:
    """Get the full permission configuration for a trust tier."""
    return TIER_PERMISSIONS.get(tier, TIER_PERMISSIONS[3])


def determine_tier(composite_rank: float, status: str) -> TrustTier:
    """Determine trust tier from composite rank and status.

    Tier 1: ranked with composite_rank >= 0.7
    Tier 2: ranked with composite_rank >= 0.4
    Tier 3: new_unranked or composite_rank < 0.4
    """
    if status == "new_unranked":
        return 3
    if composite_rank >= 0.7:
        return 1
    if composite_rank >= 0.4:
        return 2
    return 3


def format_permission_advisory(tier: TrustTier) -> str:
    """Format a human-readable permission advisory for the user."""
    perms = get_tier_permissions(tier)
    desc = get_tier_description(tier)
    mode = perms["recommended_mode"]

    lines = [
        f"Trust Tier: {tier} — {desc}",
        f"Recommended permission mode: {mode}",
    ]

    if perms["auto_allow"]:
        lines.append(f"  Auto-allow: {', '.join(sorted(perms['auto_allow']))}")
    if perms["confirm"]:
        lines.append(f"  Confirm: {', '.join(sorted(perms['confirm']))}")
    if perms["deny"]:
        lines.append(f"  Deny: {', '.join(sorted(perms['deny']))}")

    return "\n".join(lines)
