# agentrank · https://sprek.dev
"""v1-compat: agentrank_rate delegates to handle_vote for a single source of truth."""

from agentrank.tools.vote import handle_vote


async def handle_rate(session_id: str, rating: int) -> str:
    return await handle_vote(session_id, rating)
