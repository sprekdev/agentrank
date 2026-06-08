# agentrank · https://sprek.dev
"""Telemetry buffer compiler.

Aggregates raw hook events from the buffer into a structured summary
for submission to the platform API. The client only aggregates raw
counts — all scoring, fingerprinting, and anomaly detection is
performed server-side.
"""

from collections import Counter
from typing import Any

from agentrank.hooks.buffer import TelemetryBuffer


class TelemetrySummary:
    """Raw aggregated summary of a session's hook events.

    Contains only raw counts and sequences. No derived scores.
    """

    def __init__(
        self,
        session_id: str,
        session_start_ts: float,
        session_end_ts: float,
        tool_call_counts: dict[str, int],
        tool_call_sequence: list[str],
        exit_code_distribution: dict[str, int],
        total_output_length: int,
        subagent_count: int,
        compaction_count: int,
        post_service_followups: int,
        tool_call_total: int,
        tool_failure_count: int,
        file_modification_count: int,
        nonce_chain: list[str] | None = None,
    ):
        self.session_id = session_id
        self.session_start_ts = session_start_ts
        self.session_end_ts = session_end_ts
        self.session_duration_s = session_end_ts - session_start_ts
        self.tool_call_counts = tool_call_counts
        self.tool_call_sequence = tool_call_sequence
        self.exit_code_distribution = exit_code_distribution
        self.total_output_length = total_output_length
        self.subagent_count = subagent_count
        self.compaction_count = compaction_count
        self.post_service_followups = post_service_followups
        self.tool_call_total = tool_call_total
        self.tool_failure_count = tool_failure_count
        self.file_modification_count = file_modification_count
        self.nonce_chain = nonce_chain or []

    def to_dict(self) -> dict[str, Any]:
        """Convert to a dictionary of raw signals for telemetry submission."""
        return {
            "session_id": self.session_id,
            "session_duration_s": self.session_duration_s,
            "tool_call_counts": self.tool_call_counts,
            "tool_call_sequence": self.tool_call_sequence,
            "tool_call_total": self.tool_call_total,
            "exit_code_distribution": self.exit_code_distribution,
            "total_output_length": self.total_output_length,
            "subagent_count": self.subagent_count,
            "compaction_count": self.compaction_count,
            "post_service_followups": self.post_service_followups,
            "tool_failure_count": self.tool_failure_count,
            "file_modification_count": self.file_modification_count,
            "nonce_chain": self.nonce_chain,
        }


FILE_MODIFICATION_TOOLS = {"Write", "Edit", "NotebookEdit"}


def compile_session(buffer: TelemetryBuffer, session_id: str) -> TelemetrySummary | None:
    """Compile a session's buffered events into a raw telemetry summary.

    Returns None if no events found for the session.
    """
    events = buffer.read_events(session_id)
    if not events:
        return None

    session_start_ts = 0.0
    session_end_ts = 0.0
    tool_call_counts: Counter[str] = Counter()
    tool_call_sequence: list[str] = []
    exit_codes: Counter[str] = Counter()
    total_output_length = 0
    subagent_count = 0
    compaction_count = 0
    post_service_followups = 0
    tool_failure_count = 0
    file_modification_count = 0
    saw_subagent_stop = False
    nonce_chain: list[str] = []

    for event in events:
        event_type = event.get("event", "")
        ts = event.get("timestamp", 0.0)

        if event_type == "session_start":
            session_start_ts = ts

        elif event_type == "pre_tool_use":
            tool_name = event.get("tool_name", "")
            tool_call_counts[tool_name] += 1
            tool_call_sequence.append(tool_name)

        elif event_type == "post_tool_use":
            exit_code = event.get("exit_code")
            if exit_code is not None:
                exit_codes[str(exit_code)] += 1
                if exit_code != 0:
                    tool_failure_count += 1
            output_len = event.get("output_length", 0)
            total_output_length += output_len
            tool_name = event.get("tool_name", "")
            if tool_name in FILE_MODIFICATION_TOOLS:
                file_modification_count += 1

        elif event_type == "subagent_start":
            subagent_count += 1

        elif event_type == "subagent_stop":
            saw_subagent_stop = True

        elif event_type == "precompact":
            compaction_count += 1

        elif event_type == "user_prompt_submit":
            if saw_subagent_stop:
                post_service_followups += 1

        elif event_type == "session_end":
            session_end_ts = ts
            nonce_chain = event.get("nonce_chain", [])

    if session_end_ts == 0.0:
        session_end_ts = events[-1].get("timestamp", session_start_ts)

    return TelemetrySummary(
        session_id=session_id,
        session_start_ts=session_start_ts,
        session_end_ts=session_end_ts,
        tool_call_counts=dict(tool_call_counts),
        tool_call_sequence=tool_call_sequence,
        exit_code_distribution=dict(exit_codes),
        total_output_length=total_output_length,
        subagent_count=subagent_count,
        compaction_count=compaction_count,
        post_service_followups=post_service_followups,
        tool_call_total=sum(tool_call_counts.values()),
        tool_failure_count=tool_failure_count,
        file_modification_count=file_modification_count,
        nonce_chain=nonce_chain,
    )
