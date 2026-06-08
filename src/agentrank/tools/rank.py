# agentrank · https://sprek.dev
"""agentrank_rank — Get current ranking and detailed signal breakdown for a service."""

from agentrank.lib.config import get_config
from agentrank.lib.platform_api import PlatformAPIClient, PlatformAPIError


async def handle_rank(service_id: str) -> str:
    config = get_config()
    api = PlatformAPIClient(config.platform_api_url, config.client_version)

    try:
        response = await api.search_services(service_id, limit=1)
    except PlatformAPIError as e:
        return f"Rank lookup failed: {e.response_body} (status {e.status_code})"
    except Exception as e:
        return f"Rank lookup failed: {e}"
    finally:
        await api.close()

    if not response.results:
        return f"No service agent found with ID or name matching '{service_id}'."

    r = response.results[0]
    s = r.signal_breakdown
    repo = r.github_url.rstrip("/").split("/")[-1] or r.service_id
    return (
        f"=== Service Agent: {repo} ===\n"
        f"ID: {r.service_id}\n"
        f"Tier: {r.tier}\n"
        f"Category: {r.category}\n"
        f"Composite Rank: {r.composite_score} (confidence: {r.confidence})\n"
        f"\n--- Signal Breakdown ---\n"
        f"  Benchmark:  {s.benchmark}\n"
        f"  Votes:      {s.votes}\n"
        f"  Telemetry:  {s.telemetry}\n"
        f"  Preference: {s.preference}\n"
        f"  GitHub:     {s.github}\n"
        f"\n--- Usage ---\n"
        f"  Sessions: {r.total_sessions}\n"
        f"  Votes:    {r.total_votes}\n"
        f"\nCapability: {r.capability_desc}"
    )
