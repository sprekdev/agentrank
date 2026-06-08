# agentrank · https://sprek.dev
"""Hook performance benchmark.

Hooks must add < 50ms per tool call invocation.
"""

import time

import pytest

from agentrank.hooks.buffer import TelemetryBuffer
from agentrank.hooks.handlers import (
    handle_post_tool_use,
    handle_pre_tool_use,
    handle_session_start,
    handle_session_end,
    handle_precompact,
    handle_subagent_start,
    handle_subagent_stop,
)

MAX_LATENCY_MS = 50
ITERATIONS = 100


@pytest.fixture
def buffer(tmp_path):
    return TelemetryBuffer(buffer_dir=tmp_path)


@pytest.fixture(autouse=True)
def _patch_buffer(buffer, monkeypatch):
    monkeypatch.setattr("agentrank.hooks.handlers._buffer", buffer)


def _measure_avg_ms(fn, data, iterations=ITERATIONS):
    # Warm up
    fn(data)
    start = time.perf_counter()
    for _ in range(iterations):
        fn(data)
    elapsed_ms = (time.perf_counter() - start) / iterations * 1000
    return elapsed_ms


def test_session_start_latency(buffer):
    avg = _measure_avg_ms(handle_session_start, {
        "session_id": "perf-test", "cwd": "/tmp", "permission_mode": "default",
    })
    assert avg < MAX_LATENCY_MS, f"session_start avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_pre_tool_use_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_pre_tool_use, {
        "tool_name": "Read", "tool_input": {"file_path": "/test.py"}, "tool_use_id": "t1",
    })
    assert avg < MAX_LATENCY_MS, f"pre_tool_use avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_post_tool_use_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_post_tool_use, {
        "tool_name": "Bash", "tool_response": "output" * 100, "tool_use_id": "t1",
    })
    assert avg < MAX_LATENCY_MS, f"post_tool_use avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_subagent_start_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_subagent_start, {
        "subagent_id": "sa-1", "subagent_type": "general",
    })
    assert avg < MAX_LATENCY_MS, f"subagent_start avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_subagent_stop_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_subagent_stop, {
        "subagent_id": "sa-1", "reason": "done",
    })
    assert avg < MAX_LATENCY_MS, f"subagent_stop avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_precompact_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_precompact, {
        "session_id": "perf-test", "context_size": 120000,
    })
    assert avg < MAX_LATENCY_MS, f"precompact avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"


def test_session_end_latency(buffer):
    handle_session_start({"session_id": "perf-test"})
    avg = _measure_avg_ms(handle_session_end, {"reason": "user_exit"})
    assert avg < MAX_LATENCY_MS, f"session_end avg {avg:.2f}ms exceeds {MAX_LATENCY_MS}ms"
