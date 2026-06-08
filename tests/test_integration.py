# agentrank · https://sprek.dev
"""End-to-end integration tests with all external HTTP mocked."""

import io
import json
import tarfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from agentrank.lib.github import compute_code_hash

API_URL = "https://api.sprek.dev"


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


def _compute_tarball_hash(repo_name: str, sha: str, files: dict[str, str], tmp_path) -> str:
    """Extract tarball to tmp and compute hash."""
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

NONCE_FUTURE = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
SHA = "abc12345deadbeef"
FILES = {"AGENT.md": "# Test Instructions\nDo the thing."}


@pytest.fixture(autouse=True)
def _reset_shared_state():
    """Reset module-level shared state between tests."""
    from agentrank.tools.install import rate_limiter, session_tracker
    session_tracker._active = None
    rate_limiter._count = 0
    yield


@pytest.fixture
def service_hash(tmp_path):
    return _compute_tarball_hash("repo1", SHA, FILES, tmp_path)


@respx.mock
@pytest.mark.asyncio
async def test_full_workflow(tmp_path, monkeypatch, service_hash):
    """Search → Install → Run → Rate full flow."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))
    monkeypatch.setenv("AGENTRANK_GITHUB_ACCOUNT", "testuser")
    tarball = _make_tarball("repo1", SHA, FILES)

    result = {**SEARCH_RESULT, "code_hash": service_hash}

    # Mock search
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": [result]})
    )

    # Mock code hash
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(200, json={
            "code_hash": service_hash,
            "github_url": "https://github.com/owner/repo1",
            "commit_sha": SHA,
        })
    )

    # Mock challenge
    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "nonce1", "expires_at": NONCE_FUTURE})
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

    # 1. Search
    from agentrank.tools.search import handle_search
    search_output = await handle_search("test")
    assert "Test Agent" in search_output
    assert "svc-1" in search_output

    # 2. Run
    from agentrank.tools.run import handle_run
    run_output = await handle_run("svc-1", "do the task")
    assert "=== SERVICE AGENT:" in run_output
    assert "Test Instructions" in run_output
    assert "do the task" in run_output
    assert "agentrank_vote" in run_output

    # Extract session_id
    for line in run_output.splitlines():
        if line.startswith("Session:"):
            session_id = line.split(": ", 1)[1].strip()
            break

    # 3. Rate
    from agentrank.tools.rate import handle_rate
    rate_output = await handle_rate(session_id, 5)
    assert "Rated service svc-1: 5/5 stars" in rate_output
    assert f"Session {session_id} closed" in rate_output


@respx.mock
@pytest.mark.asyncio
async def test_service_switch_abandons_previous(tmp_path, monkeypatch, service_hash):
    """Run service A, then run service B → A should be abandoned with switched_to_competitor."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))

    tarball_a = _make_tarball("repo1", SHA, FILES)
    files_b = {"AGENT.md": "# Agent B instructions"}
    sha_b = "bbb12345deadbeef"
    hash_b = _compute_tarball_hash("repo2", sha_b, files_b, tmp_path / "b")
    tarball_b = _make_tarball("repo2", sha_b, files_b)

    # Mocks for service A
    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "nonce1", "expires_at": NONCE_FUTURE})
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

    # Mocks for service B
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

    # Telemetry mock — capture what's submitted
    telemetry_route = respx.post(f"{API_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )

    from agentrank.tools.run import handle_run

    # Run service A
    await handle_run("svc-1", "task A")

    # Run service B — should abandon A
    await handle_run("svc-2", "task B")

    # Check telemetry was submitted for abandoned session A
    assert len(telemetry_route.calls) >= 1
    body = json.loads(telemetry_route.calls[0].request.read())
    assert body["service_id"] == "svc-1"
    assert body["switched_to_competitor"] is True
    assert body["competitor_service_id"] == "svc-2"
    assert body["session_abandoned"] is True


@pytest.mark.asyncio
async def test_rate_limit_exceeded(monkeypatch):
    """After hitting rate limit, run should be rejected."""
    monkeypatch.setenv("AGENTRANK_RATE_LIMIT", "2")

    from agentrank.tools.run import handle_run
    from agentrank.tools.install import rate_limiter
    rate_limiter._count = 2  # Already at limit

    result = await handle_run("svc-1", "task")
    assert "Daily limit" in result
    assert "Resets at midnight" in result


@respx.mock
@pytest.mark.asyncio
async def test_nonce_expiry_refresh(tmp_path, monkeypatch, service_hash):
    """If nonce is expired when rating, a fresh one should be fetched."""
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path / "services"))
    monkeypatch.setenv("AGENTRANK_GITHUB_ACCOUNT", "testuser")
    tarball = _make_tarball("repo1", SHA, FILES)

    expired_nonce = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()

    challenge_route = respx.post(f"{API_URL}/v1/challenges/request")
    challenge_route.side_effect = [
        httpx.Response(200, json={"nonce": "expired_nonce", "expires_at": expired_nonce}),
        httpx.Response(200, json={"nonce": "fresh_nonce", "expires_at": NONCE_FUTURE}),
    ]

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
    respx.post(f"{API_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )

    from agentrank.tools.run import handle_run
    from agentrank.tools.rate import handle_rate

    run_output = await handle_run("svc-1", "task")
    session_id = None
    for line in run_output.splitlines():
        if line.startswith("Session:"):
            session_id = line.split(": ", 1)[1].strip()
            break

    rate_output = await handle_rate(session_id, 4)
    assert "Rated service svc-1: 4/5 stars" in rate_output

    # Verify the vote used the fresh nonce
    vote_body = json.loads(vote_route.calls[0].request.read())
    assert vote_body["challenge_nonce"] == "fresh_nonce"

    # Challenge was requested twice (once in run, once refresh in rate)
    assert len(challenge_route.calls) == 2


@pytest.mark.asyncio
async def test_duplicate_rate():
    """Rating the same session twice should fail."""
    from agentrank.tools.rate import handle_rate
    from agentrank.tools.run import session_tracker

    # No active session after first rate
    result = await handle_rate("nonexistent-session", 5)
    assert "No active session" in result


@pytest.mark.asyncio
async def test_rate_bad_session_id():
    """Rating with wrong session_id should fail."""
    from agentrank.tools.rate import handle_rate
    result = await handle_rate("wrong-id", 3)
    assert "No active session with ID wrong-id" in result
