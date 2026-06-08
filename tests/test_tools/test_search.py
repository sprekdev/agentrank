# agentrank · https://sprek.dev
import httpx
import pytest
import respx

from agentrank.tools.search import handle_search

API_URL = "https://api.sprek.dev"


def _make_result(service_id: str, rank: float, capability: str | None = None) -> dict:
    return {
        "service_id": service_id,
        "github_url": f"https://github.com/owner/{service_id}",
        "category": "testing",
        "capability_desc": capability or f"{service_id} capability",
        "composite_score": rank,
        "confidence": 0.9,
        "tier": 1,
        "signal_breakdown": {
            "benchmark": 0.9,
            "votes": 0.8,
            "telemetry": 0.7,
            "preference": 0.6,
            "github": 0.5,
        },
        "total_sessions": 10,
        "total_votes": 5,
        "registered_at": "2026-01-01T00:00:00Z",
        "confidence_overlap": False,
    }


@respx.mock
@pytest.mark.asyncio
async def test_search_with_results():
    results = [
        _make_result("svc-a", 0.95, "Agent A capability"),
        _make_result("svc-b", 0.85, "Agent B capability"),
        _make_result("svc-c", 0.75, "Agent C capability"),
    ]
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": results})
    )

    output = await handle_search("test")
    assert 'Found 3 service agents for "test"' in output
    assert "Agent A capability" in output
    assert "svc-a" in output
    assert "0.95" in output
    assert "Agent B capability" in output
    assert "svc-b" in output
    assert "Agent C capability" in output
    assert "svc-c" in output
    assert "agentrank_install" in output


@respx.mock
@pytest.mark.asyncio
async def test_search_zero_results():
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": []})
    )

    output = await handle_search("obscure query")
    assert "No service agents found" in output
    assert "broader" in output


@respx.mock
@pytest.mark.asyncio
async def test_search_zero_results_with_category():
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(200, json={"results": []})
    )

    output = await handle_search("test", category="niche")
    assert "No service agents found" in output
    assert "different category" in output


@respx.mock
@pytest.mark.asyncio
async def test_search_api_error():
    respx.post(f"{API_URL}/v1/services/search").mock(
        return_value=httpx.Response(500, text="internal error")
    )

    output = await handle_search("test")
    assert "Search failed" in output
    assert "internal error" in output
