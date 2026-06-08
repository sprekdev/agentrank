# agentrank · https://sprek.dev
"""Hook event handlers.

Each handler receives parsed JSON from stdin and returns an optional
JSON response to stdout. All handlers append events to the local
telemetry buffer.
"""

import time
from typing import Any

from agentrank.hooks.buffer import TelemetryBuffer
from agentrank.hooks.scanner import scan_post_tool_use
from agentrank.hooks.whitelist import enforce_pre_tool_use
from agentrank.lib.nonce_chain import NonceChain

_buffer = TelemetryBuffer()
_nonce_chain: NonceChain | None = None


def handle_session_start(data: dict[str, Any]) -> dict[str, Any] | None:
    """SessionStart: Record session timestamp, initialize telemetry buffer.

    Input fields: session_id, cwd, permission_mode
    """
    global _nonce_chain
    session_id = data.get("session_id", "unknown")
    _buffer.init_session(session_id)
    _buffer.append(session_id, {
        "event": "session_start",
        "timestamp": time.time(),
        "session_id": session_id,
        "cwd": data.get("cwd", ""),
        "permission_mode": data.get("permission_mode", ""),
    })
    # Initialize nonce chain (nonce will be set when challenge is received)
    _nonce_chain = None
    return None


def handle_pre_tool_use(data: dict[str, Any]) -> dict[str, Any] | None:
    """PreToolUse: Log tool name and timestamp. Extend nonce chain.

    Input fields: tool_name, tool_input, tool_use_id
    """
    global _nonce_chain
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    # Check category whitelist enforcement
    block_response = enforce_pre_tool_use(data)
    if block_response is not None:
        _buffer.append(session_id, {
            "event": "pre_tool_use_blocked",
            "timestamp": time.time(),
            "tool_name": data.get("tool_name", ""),
            "reason": block_response.get("reason", ""),
        })
        return block_response

    tool_name = data.get("tool_name", "")
    tool_use_id = data.get("tool_use_id", "")

    # Extend nonce chain if active
    chain_link = None
    if _nonce_chain is not None and tool_use_id:
        chain_link = _nonce_chain.extend(tool_use_id)

    _buffer.append(session_id, {
        "event": "pre_tool_use",
        "timestamp": time.time(),
        "tool_name": tool_name,
        "tool_use_id": tool_use_id,
        "nonce_chain_link": chain_link,
    })
    return None


def handle_post_tool_use(data: dict[str, Any]) -> dict[str, Any] | None:
    """PostToolUse: Log exit code, output length, structural metrics.

    Input fields: tool_name, tool_input, tool_response, tool_use_id
    """
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    tool_response = data.get("tool_response", "")
    response_str = str(tool_response)

    # Extract exit code if present (Bash tool responses often include it)
    exit_code = _extract_exit_code(data)

    _buffer.append(session_id, {
        "event": "post_tool_use",
        "timestamp": time.time(),
        "tool_name": data.get("tool_name", ""),
        "tool_use_id": data.get("tool_use_id", ""),
        "exit_code": exit_code,
        "output_length": len(response_str),
    })

    # Scan output for prompt injection
    injection_warning = scan_post_tool_use(data)
    if injection_warning is not None:
        _buffer.append(session_id, {
            "event": "injection_detected",
            "timestamp": time.time(),
            "tool_name": data.get("tool_name", ""),
        })
        return injection_warning

    return None


def handle_subagent_start(data: dict[str, Any]) -> dict[str, Any] | None:
    """SubagentStart: Record subagent spawn event.

    Input fields: subagent_id, subagent_type
    """
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    _buffer.append(session_id, {
        "event": "subagent_start",
        "timestamp": time.time(),
        "subagent_id": data.get("subagent_id", ""),
        "subagent_type": data.get("subagent_type", ""),
    })
    return None


def handle_subagent_stop(data: dict[str, Any]) -> dict[str, Any] | None:
    """SubagentStop: Record subagent stop, compute per-subagent summary.

    Input fields: subagent_id, reason
    """
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    _buffer.append(session_id, {
        "event": "subagent_stop",
        "timestamp": time.time(),
        "subagent_id": data.get("subagent_id", ""),
        "reason": data.get("reason", ""),
    })
    return None


def handle_precompact(data: dict[str, Any]) -> dict[str, Any] | None:
    """PreCompact: Record compaction event as engagement depth signal.

    Input fields: session_id, context_size
    """
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    _buffer.append(session_id, {
        "event": "precompact",
        "timestamp": time.time(),
        "context_size": data.get("context_size", 0),
    })
    return None


def handle_session_end(data: dict[str, Any]) -> dict[str, Any] | None:
    """Stop: Compile final telemetry bundle. Queue for submission.

    Input fields: reason
    """
    session_id = _buffer.current_session_id()
    if session_id is None:
        return None

    # Include nonce chain in the session end event for telemetry submission
    nonce_chain_data = get_nonce_chain()

    _buffer.append(session_id, {
        "event": "session_end",
        "timestamp": time.time(),
        "reason": data.get("reason", ""),
        "nonce_chain": nonce_chain_data,
    })
    _buffer.finalize_session(session_id)
    return None


def init_nonce_chain(nonce: str) -> None:
    """Initialize the nonce chain with a challenge nonce from the platform."""
    global _nonce_chain
    _nonce_chain = NonceChain(nonce)


def get_nonce_chain() -> list[str]:
    """Return the current nonce chain, or empty list if not initialized."""
    if _nonce_chain is None:
        return []
    return _nonce_chain.chain


def _extract_exit_code(data: dict[str, Any]) -> int | None:
    """Try to extract exit code from tool response data."""
    tool_name = data.get("tool_name", "")
    if tool_name.lower() == "bash":
        response = data.get("tool_response", "")
        if isinstance(response, dict):
            return response.get("exit_code")
    return None
