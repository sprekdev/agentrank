# agentrank · https://sprek.dev
"""Tests for hooks handlers, buffer, and compiler."""

import json

import pytest

from agentrank.hooks.buffer import TelemetryBuffer
from agentrank.hooks.compiler import TelemetrySummary, compile_session
from agentrank.hooks.handlers import (
    _buffer,
    handle_post_tool_use,
    handle_pre_tool_use,
    handle_precompact,
    handle_session_end,
    handle_session_start,
    handle_subagent_start,
    handle_subagent_stop,
)


@pytest.fixture
def buffer(tmp_path):
    """Create a TelemetryBuffer backed by a temporary directory."""
    return TelemetryBuffer(buffer_dir=tmp_path)


@pytest.fixture(autouse=True)
def _patch_handlers_buffer(buffer, monkeypatch):
    """Replace the global buffer in handlers with our test buffer."""
    monkeypatch.setattr("agentrank.hooks.handlers._buffer", buffer)


# --- Buffer tests ---


class TestTelemetryBuffer:
    def test_init_session_creates_files(self, buffer, tmp_path):
        buffer.init_session("sess-1")
        assert (tmp_path / "sess-1.jsonl").exists()
        assert (tmp_path / "_current_session").read_text() == "sess-1"

    def test_current_session_id(self, buffer):
        assert buffer.current_session_id() is None
        buffer.init_session("sess-1")
        assert buffer.current_session_id() == "sess-1"

    def test_append_and_read_events(self, buffer):
        buffer.init_session("sess-1")
        buffer.append("sess-1", {"event": "test", "value": 1})
        buffer.append("sess-1", {"event": "test", "value": 2})
        events = buffer.read_events("sess-1")
        assert len(events) == 2
        assert events[0]["value"] == 1
        assert events[1]["value"] == 2

    def test_read_events_empty_session(self, buffer):
        assert buffer.read_events("nonexistent") == []

    def test_finalize_session(self, buffer):
        buffer.init_session("sess-1")
        assert not buffer.is_finalized("sess-1")
        buffer.finalize_session("sess-1")
        assert buffer.is_finalized("sess-1")
        assert buffer.current_session_id() is None

    def test_list_finalized_sessions(self, buffer):
        buffer.init_session("sess-1")
        buffer.finalize_session("sess-1")
        buffer.init_session("sess-2")
        buffer.finalize_session("sess-2")
        finalized = buffer.list_finalized_sessions()
        assert set(finalized) == {"sess-1", "sess-2"}

    def test_cleanup_session(self, buffer, tmp_path):
        buffer.init_session("sess-1")
        buffer.append("sess-1", {"event": "test"})
        buffer.finalize_session("sess-1")
        buffer.cleanup_session("sess-1")
        assert not (tmp_path / "sess-1.jsonl").exists()
        assert not (tmp_path / "sess-1.finalized").exists()


# --- Handler tests ---


class TestSessionStartHandler:
    def test_records_session(self, buffer):
        result = handle_session_start({
            "session_id": "sess-1",
            "cwd": "/project",
            "permission_mode": "default",
        })
        assert result is None
        events = buffer.read_events("sess-1")
        assert len(events) == 1
        assert events[0]["event"] == "session_start"
        assert events[0]["session_id"] == "sess-1"
        assert events[0]["cwd"] == "/project"


class TestPreToolUseHandler:
    def test_logs_tool_call(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        result = handle_pre_tool_use({
            "tool_name": "Read",
            "tool_input": {"file_path": "/test.py"},
            "tool_use_id": "tu-1",
        })
        assert result is None
        events = buffer.read_events("sess-1")
        assert len(events) == 2
        tool_event = events[1]
        assert tool_event["event"] == "pre_tool_use"
        assert tool_event["tool_name"] == "Read"

    def test_no_session_returns_none(self, buffer):
        result = handle_pre_tool_use({"tool_name": "Read"})
        assert result is None


class TestPostToolUseHandler:
    def test_logs_output_metrics(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_post_tool_use({
            "tool_name": "Bash",
            "tool_input": {"command": "echo hello"},
            "tool_response": {"exit_code": 0, "output": "hello"},
            "tool_use_id": "tu-1",
        })
        events = buffer.read_events("sess-1")
        post = events[1]
        assert post["event"] == "post_tool_use"
        assert post["output_length"] > 0

    def test_extracts_bash_exit_code(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_post_tool_use({
            "tool_name": "Bash",
            "tool_response": {"exit_code": 1},
            "tool_use_id": "tu-1",
        })
        events = buffer.read_events("sess-1")
        post = events[1]
        assert post["exit_code"] == 1


class TestSubagentHandlers:
    def test_subagent_start(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_subagent_start({
            "subagent_id": "sa-1",
            "subagent_type": "general",
        })
        events = buffer.read_events("sess-1")
        assert events[1]["event"] == "subagent_start"
        assert events[1]["subagent_id"] == "sa-1"

    def test_subagent_stop(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_subagent_stop({
            "subagent_id": "sa-1",
            "reason": "completed",
        })
        events = buffer.read_events("sess-1")
        assert events[1]["event"] == "subagent_stop"
        assert events[1]["reason"] == "completed"


class TestPrecompactHandler:
    def test_records_compaction(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_precompact({
            "session_id": "sess-1",
            "context_size": 120000,
        })
        events = buffer.read_events("sess-1")
        assert events[1]["event"] == "precompact"
        assert events[1]["context_size"] == 120000


class TestSessionEndHandler:
    def test_finalizes_session(self, buffer):
        handle_session_start({"session_id": "sess-1"})
        handle_session_end({"reason": "user_exit"})
        events = buffer.read_events("sess-1")
        assert events[-1]["event"] == "session_end"
        assert buffer.is_finalized("sess-1")
        assert buffer.current_session_id() is None


# --- Compiler tests ---


class TestCompiler:
    def _populate_session(self, buffer):
        buffer.init_session("sess-1")
        buffer.append("sess-1", {
            "event": "session_start", "timestamp": 1000.0,
            "session_id": "sess-1",
        })
        buffer.append("sess-1", {
            "event": "pre_tool_use", "timestamp": 1001.0,
            "tool_name": "Read", "tool_use_id": "t1",
        })
        buffer.append("sess-1", {
            "event": "post_tool_use", "timestamp": 1001.5,
            "tool_name": "Read", "tool_use_id": "t1",
            "exit_code": None, "output_length": 500,
        })
        buffer.append("sess-1", {
            "event": "pre_tool_use", "timestamp": 1002.0,
            "tool_name": "Bash", "tool_use_id": "t2",
        })
        buffer.append("sess-1", {
            "event": "post_tool_use", "timestamp": 1003.0,
            "tool_name": "Bash", "tool_use_id": "t2",
            "exit_code": 0, "output_length": 100,
        })
        buffer.append("sess-1", {
            "event": "pre_tool_use", "timestamp": 1004.0,
            "tool_name": "Write", "tool_use_id": "t3",
        })
        buffer.append("sess-1", {
            "event": "post_tool_use", "timestamp": 1004.5,
            "tool_name": "Write", "tool_use_id": "t3",
            "exit_code": None, "output_length": 50,
        })
        buffer.append("sess-1", {
            "event": "subagent_start", "timestamp": 1005.0,
            "subagent_id": "sa-1", "subagent_type": "general",
        })
        buffer.append("sess-1", {
            "event": "precompact", "timestamp": 1006.0,
            "context_size": 100000,
        })
        buffer.append("sess-1", {
            "event": "subagent_stop", "timestamp": 1010.0,
            "subagent_id": "sa-1", "reason": "done",
        })
        buffer.append("sess-1", {
            "event": "session_end", "timestamp": 1020.0,
            "reason": "user_exit",
        })

    def test_compile_basic(self, buffer):
        self._populate_session(buffer)
        summary = compile_session(buffer, "sess-1")
        assert summary is not None
        assert summary.session_id == "sess-1"
        assert summary.session_duration_s == pytest.approx(20.0)
        assert summary.tool_call_total == 3
        assert summary.tool_call_counts == {"Read": 1, "Bash": 1, "Write": 1}
        assert summary.tool_call_sequence == ["Read", "Bash", "Write"]
        assert summary.subagent_count == 1
        assert summary.compaction_count == 1
        assert summary.file_modification_count == 1
        assert summary.total_output_length == 650

    def test_compile_exit_codes(self, buffer):
        self._populate_session(buffer)
        summary = compile_session(buffer, "sess-1")
        assert summary.exit_code_distribution == {"0": 1}

    def test_compile_empty_session(self, buffer):
        result = compile_session(buffer, "nonexistent")
        assert result is None

    def test_to_dict(self, buffer):
        self._populate_session(buffer)
        summary = compile_session(buffer, "sess-1")
        d = summary.to_dict()
        assert d["session_id"] == "sess-1"
        assert d["tool_call_total"] == 3
        assert "exit_code_distribution" in d
        assert "tool_diversity" not in d
        assert "exit_success_rate" not in d
