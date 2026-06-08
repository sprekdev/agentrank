# agentrank · https://sprek.dev
"""Local telemetry buffer.

Append-only JSON lines file for buffering hook events locally.
Each session gets its own buffer file. The compiler (compiler.py)
aggregates buffer contents into a submission bundle on session end.
"""

import json
from pathlib import Path
from typing import Any


DEFAULT_BUFFER_DIR = Path.home() / ".agentrank" / "telemetry"


class TelemetryBuffer:
    """Manages append-only telemetry buffer files.

    Buffer files are stored as JSON lines at:
        ~/.agentrank/telemetry/{session_id}.jsonl

    Session metadata is tracked in:
        ~/.agentrank/telemetry/_current_session
    """

    def __init__(self, buffer_dir: Path | None = None):
        self._buffer_dir = buffer_dir or DEFAULT_BUFFER_DIR
        self._buffer_dir.mkdir(parents=True, exist_ok=True)

    @property
    def buffer_dir(self) -> Path:
        return self._buffer_dir

    def init_session(self, session_id: str) -> None:
        """Initialize a new session buffer file and mark it as current."""
        session_file = self._session_path(session_id)
        session_file.touch()
        current_marker = self._buffer_dir / "_current_session"
        current_marker.write_text(session_id)

    def current_session_id(self) -> str | None:
        """Return the current session ID, or None if no active session."""
        current_marker = self._buffer_dir / "_current_session"
        if current_marker.exists():
            sid = current_marker.read_text().strip()
            if sid:
                return sid
        return None

    def append(self, session_id: str, event: dict[str, Any]) -> None:
        """Append an event to the session's buffer file."""
        session_file = self._session_path(session_id)
        with open(session_file, "a") as f:
            f.write(json.dumps(event) + "\n")

    def read_events(self, session_id: str) -> list[dict[str, Any]]:
        """Read all events from a session's buffer file."""
        session_file = self._session_path(session_id)
        if not session_file.exists():
            return []
        events = []
        with open(session_file) as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
        return events

    def finalize_session(self, session_id: str) -> None:
        """Mark a session as finalized (ready for submission)."""
        finalized_marker = self._buffer_dir / f"{session_id}.finalized"
        finalized_marker.touch()
        # Clear current session marker
        current_marker = self._buffer_dir / "_current_session"
        if current_marker.exists():
            current_id = current_marker.read_text().strip()
            if current_id == session_id:
                current_marker.unlink()

    def is_finalized(self, session_id: str) -> bool:
        """Check if a session has been finalized."""
        return (self._buffer_dir / f"{session_id}.finalized").exists()

    def list_finalized_sessions(self) -> list[str]:
        """List all session IDs that have been finalized but not yet submitted."""
        return [
            p.stem
            for p in self._buffer_dir.glob("*.finalized")
        ]

    def cleanup_session(self, session_id: str) -> None:
        """Remove buffer and marker files for a submitted session."""
        for suffix in (".jsonl", ".finalized"):
            path = self._buffer_dir / f"{session_id}{suffix}"
            if path.exists():
                path.unlink()

    def _session_path(self, session_id: str) -> Path:
        return self._buffer_dir / f"{session_id}.jsonl"
