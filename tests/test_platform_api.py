# agentrank · https://sprek.dev
import httpx
import pytest
import pytest_asyncio
import respx

from agentrank.lib.platform_api import PlatformAPIClient, PlatformAPIError
from agentrank.models import TelemetryBundle, VotePayload

BASE_URL = "https://api.sprek.dev"
VERSION = "0.1.0"


@pytest_asyncio.fixture
async def client():
    c = PlatformAPIClient(BASE_URL, VERSION)
    yield c
    await c.close()


SEARCH_RESULT = {
    "service_id": "svc-1",
    "github_url": "https://github.com/owner/repo",
    "category": "testing",
    "capability_desc": "Test Agent",
    "composite_score": 0.85,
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


@respx.mock
@pytest.mark.asyncio
async def test_search_services(client):
    respx.post(f"{BASE_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": [SEARCH_RESULT]})
    )
    response = await client.search_services("test", category="testing", limit=5)
    assert len(response.results) == 1
    assert response.results[0].service_id == "svc-1"
    assert response.results[0].capability_desc == "Test Agent"
    assert response.close_matches == []

    req = respx.calls.last.request
    assert req.headers["X-Client-Version"] == VERSION
    body = req.read()
    import json
    parsed = json.loads(body)
    assert parsed == {"query": "test", "category": "testing", "limit": 5}


@respx.mock
@pytest.mark.asyncio
async def test_search_services_minimal(client):
    respx.post(f"{BASE_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    response = await client.search_services("nothing")
    assert response.results == []
    assert response.close_matches == []

    import json
    body = json.loads(respx.calls.last.request.read())
    assert body == {"query": "nothing"}


@respx.mock
@pytest.mark.asyncio
async def test_get_code_hash(client):
    respx.get(f"{BASE_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(
            200,
            json={
                "code_hash": "deadbeef",
                "github_url": "https://github.com/o/r",
                "commit_sha": "abc123",
            },
        )
    )
    info = await client.get_code_hash("svc-1")
    assert info.code_hash == "deadbeef"
    assert info.commit_sha == "abc123"


@respx.mock
@pytest.mark.asyncio
async def test_submit_telemetry(client):
    respx.post(f"{BASE_URL}/v1/telemetry/submit").mock(
        return_value=httpx.Response(200, json={"accepted": True})
    )
    bundle = TelemetryBundle(
        service_id="svc-1",
        code_version_hash="hash",
        session_started_at="2026-01-01T00:00:00Z",
        session_duration_s=120.0,
        session_completed=True,
        session_abandoned=False,
        follow_up_count=0,
        correction_count=0,
        repeat_invocation=False,
        switched_to_competitor=False,
        challenge_nonce="nonce",
        client_version=VERSION,
        device_fingerprint="fp",
    )
    result = await client.submit_telemetry(bundle)
    assert result is True


@respx.mock
@pytest.mark.asyncio
async def test_submit_vote(client):
    # Server returns 201 with vote_id/voter_id/effective_weight/etc.
    # (matches src/api/votes.ts response). _request raises on non-2xx,
    # so submit_vote returns True purely on status, not body shape.
    respx.post(f"{BASE_URL}/v1/votes/submit").mock(
        return_value=httpx.Response(
            201,
            json={
                "vote_id": "v-1",
                "voter_id": "vr-1",
                "effective_weight": 0.5,
                "calibration_k": 0.5,
                "trust_score": 0.0,
            },
        )
    )
    vote = VotePayload(
        service_id="svc-1",
        rating=5,
        github_account="testuser",
        device_fingerprint="fp",
        session_id="sess-1",
        challenge_nonce="nonce",
        client_version=VERSION,
    )
    result = await client.submit_vote(vote)
    assert result is True


@respx.mock
@pytest.mark.asyncio
async def test_request_challenge(client):
    respx.post(f"{BASE_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(
            200, json={"nonce": "abc", "expires_at": "2026-01-01T01:00:00Z"}
        )
    )
    challenge = await client.request_challenge("svc-1")
    assert challenge.nonce == "abc"

    import json
    body = json.loads(respx.calls.last.request.read())
    assert body == {"service_id": "svc-1"}


@respx.mock
@pytest.mark.asyncio
async def test_report_service(client):
    respx.post(f"{BASE_URL}/v1/services/svc-1/report").mock(
        return_value=httpx.Response(200, json={"report_id": "rpt-1"})
    )
    report_id = await client.report_service("svc-1", "spam", details="lots of spam")
    assert report_id == "rpt-1"

    import json
    body = json.loads(respx.calls.last.request.read())
    assert body == {"reason": "spam", "details": "lots of spam"}


@respx.mock
@pytest.mark.asyncio
async def test_4xx_raises_without_retry(client):
    respx.post(f"{BASE_URL}/v1/services/search").mock(
        return_value=httpx.Response(404, text="not found")
    )
    with pytest.raises(PlatformAPIError) as exc_info:
        await client.search_services("test")
    assert exc_info.value.status_code == 404
    assert len(respx.calls) == 1  # no retry


@respx.mock
@pytest.mark.asyncio
async def test_5xx_retries_then_raises(client):
    respx.post(f"{BASE_URL}/v1/services/search").mock(
        return_value=httpx.Response(500, text="server error")
    )
    with pytest.raises(PlatformAPIError) as exc_info:
        await client.search_services("test")
    assert exc_info.value.status_code == 500
    assert len(respx.calls) == 2  # 1 original + 1 retry


@respx.mock
@pytest.mark.asyncio
async def test_5xx_retry_succeeds(client):
    route = respx.post(f"{BASE_URL}/v1/services/search")
    route.side_effect = [
        httpx.Response(500, text="server error"),
        httpx.Response(200, json={"results": []}),
    ]
    response = await client.search_services("test")
    assert response.results == []
    assert response.close_matches == []
    assert len(respx.calls) == 2


@respx.mock
@pytest.mark.asyncio
async def test_transport_error_retries_then_raises(client):
    respx.post(f"{BASE_URL}/v1/services/search").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    with pytest.raises(httpx.ConnectError):
        await client.search_services("test")
    assert len(respx.calls) == 2  # 1 original + 1 retry
