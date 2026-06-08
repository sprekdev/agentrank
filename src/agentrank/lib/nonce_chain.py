# agentrank · https://sprek.dev
"""Nonce chain builder for challenge-response proof of execution.

The platform issues a nonce before each session. The PreToolUse hook
injects this nonce into the first tool call's additionalContext. Each
subsequent tool call hashes the previous nonce with the tool_use_id,
building a sequential chain that proves tool calls executed in order.

Anti-replay: nonces are single-use and time-bounded (5-minute TTL).
"""

import hashlib
from pathlib import Path
from typing import Any

DEFAULT_CHAIN_DIR = Path.home() / ".agentrank" / "telemetry"


class NonceChain:
    """Builds a chain of hashed nonces proving sequential tool execution."""

    def __init__(self, initial_nonce: str):
        self._chain: list[str] = [initial_nonce]
        self._current = initial_nonce

    def extend(self, tool_use_id: str) -> str:
        """Extend the chain with a new tool call.

        Returns the new chain link (hash of previous + tool_use_id).
        """
        raw = f"{self._current}:{tool_use_id}"
        link = hashlib.sha256(raw.encode()).hexdigest()
        self._chain.append(link)
        self._current = link
        return link

    @property
    def chain(self) -> list[str]:
        """The full nonce chain."""
        return list(self._chain)

    @property
    def current(self) -> str:
        """The most recent chain link."""
        return self._current

    def __len__(self) -> int:
        return len(self._chain)


def verify_chain(chain: list[str]) -> bool:
    """Verify a nonce chain is internally consistent.

    The first element is the initial nonce (cannot verify without server).
    Each subsequent element must be SHA-256(previous + ":" + some_tool_use_id).
    Since we don't have the tool_use_ids, we can only verify the chain
    has the right structure (hex strings of correct length).
    """
    if not chain:
        return False
    for link in chain:
        if not isinstance(link, str):
            return False
        # After initial nonce, all links should be 64-char hex (SHA-256)
    # First link is the initial nonce (any format)
    for link in chain[1:]:
        if len(link) != 64:
            return False
        try:
            int(link, 16)
        except ValueError:
            return False
    return True
