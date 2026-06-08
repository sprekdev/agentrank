# agentrank · https://sprek.dev
"""End-to-end integration test: full flow from hooks through telemetry.

Tests the complete v2.0 user journey:
1. Session start (hook)
2. agentrank_search → results
3. agentrank_install → download, verify, session started
4. Tool calls during execution (hooks capture telemetry)
5. agentrank_vote → vote + telemetry submitted, session closed
6. Verify compiled telemetry summary matches expectations
"""

import io
import json
import tarfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from agentrank.hooks.buffer import TelemetryBuffer
from agentrank.hooks.compiler import compile_session
from agentrank.hooks.handlers import (
    handle_post_tool_use,
    handle_pre_tool_use,
    handle_precompact,
    handle_session_end,
    handle_session_start,
    handle_subagent_start,
    handle_subagent_stop,
    init_nonce_chain,
)
from agentrank.lib.github import compute_code_hash
from agentrank.lib.nonce_chain import verify_chain
from agentrank.lib.trust_tier import determine_tier, format_permission_advisory

API_URL = "https://api.sprek.dev"
NONCE_FUTURE = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
SHA = "abc12345deadbeef"
FILES = {"AGENT.md": "# Test Agent\nDo the thing properly."}


def _make_tarball(repo_name, sha, files):
    buf = io.BytesIO()
    root_prefix = f"{repo_name}-{sha}"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name=root_prefix)
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name=f"{root_prefix}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _compute_hash(repo_name, sha, files, tmp_path):
    tarball = _make_tarball(repo_name, sha, files)
    d = tmp_path / "hc"
    d.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        members = tar.getmembers()
        root_prefix = members[0].name + "/"
        for m in members:
            if m.name == root_prefix.rstrip("/"):
                continue
            m.name = m.name[len(root_prefix):]
            if not m.name:
                continue
            tar.extract(m, d, filter="data")
    return compute_code_hash(str(d))


@pytest.fixture(autouse=True)
def _reset():
    from agentrank.tools.install import rate_limiter, session_tracker
    session_tracker._active = None
    rate_limiter._count = 0
    yield


@pytest.fixture
def buffer(tmp_path):
    return TelemetryBuffer(buffer_dir=tmp_path / "telemetry")


@pytest.fixture
def _patch_buffer(buffer, monkeypatch):
    monkeypatch.setattr("agentrank.hooks.handlers._buffer", buffer)


@respx.mock
@pytest.mark.asyncio
async def test_full_e2e_with_hooks(tmp_path, monkeypatch, buffer, _patch_buffer):
    """Complete e2e: hooks -> search -> install -> tool calls -> vote -> telemetry."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))
    monkeypatch.setenv("AGENTRANK_GITHUB_ACCOUNT", "testuser")
    service_hash = _compute_hash("repo1", SHA, FILES, tmp_path / "h")
    tarball = _make_tarball("repo1", SHA, FILES)

    # --- Mock all API calls ---
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": [{
            "service_id": "svc-1",
            "github_url": "https://github.com/owner/repo1",
            "category": "testing",
            "capability_desc": "Test Agent",
            "composite_score": 0.85,
            "confidence": 0.9,
            "tier": 1,
            "signal_breakdown": {
                "benchmark": 0.8, "votes": 0.5, "telemetry": 0.5,
                "preference": 0.5, "github": 0.5,
            },
            "total_sessions": 10,
            "total_votes": 5,
            "registered_at": "2026-01-01T00:00:00Z",
            "confidence_overlap": False,
        }]})
    )
    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "challenge-nonce-1", "expires_at": NONCE_FUTURE})
    )
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(200, json={
            "code_hash": service_hash,
            "github_url": "https://github.com/owner/repo1",
            "commit_sha": SHA,
        })
    )
    respx.get(f"https://github.com/owner/repo1/archive/{SHA}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball)
    )
    vote_route = respx.post(f"{API_URL}/v1/votes/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )
    telemetry_route = respx.post(f"{API_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )

    # === Step 1: Session starts (hook fires) ===
    handle_session_start({"session_id": "e2e-session", "cwd": "/project", "permission_mode": "default"})

    # Initialize nonce chain with challenge nonce
    init_nonce_chain("challenge-nonce-1")

    # === Step 2: Search ===
    from agentrank.tools.search import handle_search
    search_out = await handle_search("test agent")
    assert "Test Agent" in search_out

    # === Step 3: Install (Mode A) ===
    from agentrank.tools.install import handle_install
    install_out = await handle_install("svc-1")
    assert "VERIFIED" in install_out
    assert "agentrank_vote" in install_out

    session_id = None
    for line in install_out.splitlines():
        if line.startswith("Session:"):
            session_id = line.split(": ", 1)[1].strip()
            break
    assert session_id is not None

    # === Step 4: Simulate tool calls during execution (hooks fire) ===
    # Read some files
    handle_pre_tool_use({"tool_name": "Read", "tool_input": {}, "tool_use_id": "tu-1"})
    handle_post_tool_use({"tool_name": "Read", "tool_response": "file content...", "tool_use_id": "tu-1"})

    handle_pre_tool_use({"tool_name": "Grep", "tool_input": {}, "tool_use_id": "tu-2"})
    handle_post_tool_use({"tool_name": "Grep", "tool_response": "matches...", "tool_use_id": "tu-2"})

    # Run some commands
    handle_pre_tool_use({"tool_name": "Bash", "tool_input": {"command": "pytest"}, "tool_use_id": "tu-3"})
    handle_post_tool_use({"tool_name": "Bash", "tool_response": {"exit_code": 0, "output": "5 passed"}, "tool_use_id": "tu-3"})

    # Write a file
    handle_pre_tool_use({"tool_name": "Write", "tool_input": {}, "tool_use_id": "tu-4"})
    handle_post_tool_use({"tool_name": "Write", "tool_response": "ok", "tool_use_id": "tu-4"})

    # Edit a file
    handle_pre_tool_use({"tool_name": "Edit", "tool_input": {}, "tool_use_id": "tu-5"})
    handle_post_tool_use({"tool_name": "Edit", "tool_response": "ok", "tool_use_id": "tu-5"})

    # Subagent
    handle_subagent_start({"subagent_id": "sa-1", "subagent_type": "general"})
    handle_subagent_stop({"subagent_id": "sa-1", "reason": "done"})

    # Compaction event
    handle_precompact({"session_id": "e2e-session", "context_size": 100000})

    # === Step 5: Vote ===
    from agentrank.tools.vote import handle_vote
    vote_out = await handle_vote(session_id, 4)
    assert "Rated service svc-1: 4/5 stars" in vote_out

    # === Step 6: Session ends (hook fires) ===
    handle_session_end({"reason": "user_exit"})

    # === Verify: Telemetry buffer contents ===
    events = buffer.read_events("e2e-session")
    event_types = [e["event"] for e in events]
    assert "session_start" in event_types
    assert "pre_tool_use" in event_types
    assert "post_tool_use" in event_types
    assert "subagent_start" in event_types
    assert "subagent_stop" in event_types
    assert "precompact" in event_types
    assert "session_end" in event_types

    # === Verify: Compiled summary (raw data only, no derived scores) ===
    summary = compile_session(buffer, "e2e-session")
    assert summary is not None
    assert summary.tool_call_total == 5  # Read, Grep, Bash, Write, Edit
    assert summary.subagent_count == 1
    assert summary.compaction_count == 1
    assert summary.file_modification_count == 2  # Write + Edit
    assert "Read" in summary.tool_call_counts
    assert "Bash" in summary.tool_call_counts

    # Verify raw data dict has no derived scores
    raw = summary.to_dict()
    assert "tool_diversity" not in raw
    assert "exit_success_rate" not in raw

    # === Verify: Trust tier ===
    tier = determine_tier(0.85, "ranked")
    assert tier == 1
    advisory = format_permission_advisory(tier)
    assert "Trusted" in advisory

    # === Verify: Nonce chain in session end ===
    end_event = next(e for e in events if e["event"] == "session_end")
    chain = end_event.get("nonce_chain", [])
    assert len(chain) > 0
    assert verify_chain(chain)

    # === Verify: Vote was submitted ===
    assert len(vote_route.calls) >= 1

    # === Verify: Session finalized ===
    assert buffer.is_finalized("e2e-session")
