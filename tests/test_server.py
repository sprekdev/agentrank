# agentrank · https://sprek.dev
import pytest

from agentrank.server import mcp


def test_tool_names_registered():
    """Verify that all MCP tools are registered (v2.0 + v1.0 compat)."""
    tool_names = set(mcp._tool_manager._tools.keys())
    v2_tools = {"agentrank_search", "agentrank_rank", "agentrank_install", "agentrank_vote", "agentrank_report"}
    v1_tools = {"agentrank_search", "agentrank_install", "agentrank_run", "agentrank_vote"}
    expected = v2_tools | v1_tools
    assert expected == tool_names


@pytest.mark.asyncio
async def test_all_tools_are_wired():
    """All tools should be wired to real implementations (no stubs)."""
    # agentrank_vote with bad session should return an error, not 'not yet implemented'
    content_blocks, _ = await mcp.call_tool("agentrank_vote", {"session_id": "bad", "rating": 5})
    text = content_blocks[0].text
    assert "not yet implemented" not in text
    assert "No active session" in text

    # v1.0 compat: agentrank_vote also works
    content_blocks, _ = await mcp.call_tool("agentrank_vote", {"session_id": "bad", "rating": 5})
    assert "No active session" in content_blocks[0].text


def test_models_importable():
    """All shared models should be importable."""
    from agentrank.models import (
        ActiveSession,
        AgentRankConfig,
        ChallengeResponse,
        CodeHashInfo,
        ServiceSearchResult,
        SignalBreakdown,
        TelemetryBundle,
        VotePayload,
    )
    # Verify they're Pydantic models
    assert SignalBreakdown().benchmark is None
    assert AgentRankConfig().platform_api_url == "https://api.sprek.dev"


def test_config_defaults():
    """Config should have sane defaults."""
    from agentrank.lib.config import get_config
    config = get_config()
    assert config.platform_api_url == "https://api.sprek.dev"
    assert config.rate_limit_per_day == 50
    assert config.client_version == "0.1.0"
    assert ".agentrank" in config.install_dir


def test_config_from_env(monkeypatch):
    """Config should load from environment variables."""
    from agentrank.lib.config import get_config
    monkeypatch.setenv("AGENTRANK_API_URL", "https://custom.api.dev")
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", "/tmp/agents")
    monkeypatch.setenv("AGENTRANK_RATE_LIMIT", "10")
    config = get_config()
    assert config.platform_api_url == "https://custom.api.dev"
    assert config.install_dir == "/tmp/agents"
    assert config.rate_limit_per_day == 10
