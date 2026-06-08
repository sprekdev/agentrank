# agentrank · https://sprek.dev
"""End-to-end integration tests for v2.0 MCP tools (agentrank_*)."""

import io
import json
import tarfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from agentrank.lib.github import compute_code_hash

API_URL = "https://api.sprek.dev"
NONCE_FUTURE = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
SHA = "abc12345deadbeef"
FILES = {"AGENT.md": "# Test Instructions\nDo the thing."}


def _make_tarball(repo_name: str, sha: str, files: dict[str, str]) -> bytes:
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


def _compute_tarball_hash(repo_name, sha, files, tmp_path):
    tarball = _make_tarball(repo_name, sha, files)
    extract_dir = tmp_path / "hash_calc"
    extract_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        members = tar.getmembers()
        root_prefix = members[0].name + "/"
        for member in members:
            if member.name == root_prefix.rstrip("/"):
                continue
            member.name = member.name[len(root_prefix):]
            if not member.name:
                continue
            tar.extract(member, extract_dir, filter="data")
    return compute_code_hash(str(extract_dir))


SEARCH_RESULT = {
    "service_id": "svc-1",
    "github_url": "https://github.com/owner/repo1",
    "category": "testing",
    "capability_desc": "Test Agent",
    "composite_score": 0.9,
    "confidence": 0.9,
    "tier": 1,
    "signal_breakdown": {
        "benchmark": 0.9, "votes": 0.5, "telemetry": 0.5,
        "preference": 0.5, "github": 0.5,
    },
    "total_sessions": 10,
    "total_votes": 5,
    "registered_at": "2026-01-01T00:00:00Z",
    "confidence_overlap": False,
}


@pytest.fixture(autouse=True)
def _reset_shared_state():
    from agentrank.tools.install import rate_limiter, session_tracker
    session_tracker._active = None
    rate_limiter._count = 0
    yield


@pytest.fixture
def service_hash(tmp_path):
    return _compute_tarball_hash("repo1", SHA, FILES, tmp_path)


@respx.mock
@pytest.mark.asyncio
async def test_agentrank_search_rank_install_vote_flow(tmp_path, monkeypatch, service_hash):
    """Full v2.0 flow: search -> rank -> install -> vote."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))
    monkeypatch.setenv("AGENTRANK_GITHUB_ACCOUNT", "testuser")
    tarball = _make_tarball("repo1", SHA, FILES)

    result = {**SEARCH_RESULT, "code_hash": service_hash}

    # Mock search
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": [result]})
    )
    # Mock challenge
    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "nonce1", "expires_at": NONCE_FUTURE})
    )
    # Mock code hash
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(200, json={
            "code_hash": service_hash,
            "github_url": "https://github.com/owner/repo1",
            "commit_sha": SHA,
        })
    )
    # Mock GitHub tarball
    respx.get(f"https://github.com/owner/repo1/archive/{SHA}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball)
    )
    # Mock vote + telemetry
    respx.post(f"{API_URL}/v1/votes/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )
    respx.post(f"{API_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )

    # 1. agentrank_search
    from agentrank.tools.search import handle_search
    search_output = await handle_search("test")
    assert "Test Agent" in search_output
    assert "svc-1" in search_output

    # 2. agentrank_rank
    from agentrank.tools.rank import handle_rank
    rank_output = await handle_rank("svc-1")
    assert "Test Agent" in rank_output
    assert "Composite Rank" in rank_output
    assert "Signal Breakdown" in rank_output

    # 3. agentrank_install
    from agentrank.tools.install import handle_install
    install_output = await handle_install("svc-1")
    assert "=== SERVICE AGENT: svc-1 ===" in install_output
    assert "VERIFIED" in install_output
    assert "Test Instructions" in install_output
    assert "agentrank_vote" in install_output

    # Extract session_id
    session_id = None
    for line in install_output.splitlines():
        if line.startswith("Session:"):
            session_id = line.split(": ", 1)[1].strip()
            break
    assert session_id is not None

    # 4. agentrank_vote
    from agentrank.tools.vote import handle_vote
    vote_output = await handle_vote(session_id, 5)
    assert "Rated service svc-1: 5/5 stars" in vote_output
    assert f"Session {session_id} closed" in vote_output


@respx.mock
@pytest.mark.asyncio
async def test_agentrank_report(tmp_path, monkeypatch):
    """agentrank_report submits a report."""
    respx.post(f"{API_URL}/v1/services/svc-1/report").mock(
        return_value=httpx.Response(200, json={"report_id": "rpt-123"})
    )

    from agentrank.tools.report import handle_report
    output = await handle_report("svc-1", "security concern", "suspicious behavior")
    assert "Report submitted" in output
    assert "rpt-123" in output


@respx.mock
@pytest.mark.asyncio
async def test_agentrank_install_service_switch(tmp_path, monkeypatch, service_hash):
    """Install service A then service B — A should be abandoned."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))

    tarball_a = _make_tarball("repo1", SHA, FILES)
    files_b = {"AGENT.md": "# Agent B"}
    sha_b = "bbb12345deadbeef"
    hash_b = _compute_tarball_hash("repo2", sha_b, files_b, tmp_path / "b")
    tarball_b = _make_tarball("repo2", sha_b, files_b)

    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "n1", "expires_at": NONCE_FUTURE})
    )
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(200, json={
            "code_hash": service_hash,
            "github_url": "https://github.com/owner/repo1",
            "commit_sha": SHA,
        })
    )
    respx.get(f"https://github.com/owner/repo1/archive/{SHA}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball_a)
    )
    respx.get(f"{API_URL}/v1/services/svc-2/code-hash").mock(
        return_value=httpx.Response(200, json={
            "code_hash": hash_b,
            "github_url": "https://github.com/owner/repo2",
            "commit_sha": sha_b,
        })
    )
    respx.get(f"https://github.com/owner/repo2/archive/{sha_b}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball_b)
    )
    telemetry_route = respx.post(f"{API_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )

    from agentrank.tools.install import handle_install
    await handle_install("svc-1")
    await handle_install("svc-2")

    assert len(telemetry_route.calls) >= 1
    body = json.loads(telemetry_route.calls[0].request.read())
    assert body["service_id"] == "svc-1"
    assert body["switched_to_competitor"] is True
    assert body["competitor_service_id"] == "svc-2"


@pytest.mark.asyncio
async def test_agentrank_vote_bad_session():
    """agentrank_vote with invalid session returns error."""
    from agentrank.tools.vote import handle_vote
    result = await handle_vote("bad-session-id", 5)
    assert "No active session" in result


@pytest.mark.asyncio
async def test_agentrank_vote_invalid_rating():
    """agentrank_vote with out-of-range rating returns error."""
    from agentrank.tools.vote import handle_vote
    result = await handle_vote("any-session", 6)
    assert "Invalid rating" in result
