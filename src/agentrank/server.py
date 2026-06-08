# agentrank · https://sprek.dev
import logging
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(server: FastMCP):
    yield
    # Shutdown: abandon active session if any
    try:
        from agentrank.tools.install import session_tracker

        active = session_tracker.end_session()
        if active and not active.telemetry_sent:
            from agentrank.lib.config import get_config
            from agentrank.lib.platform_api import PlatformAPIClient
            from agentrank.lib.telemetry import submit_telemetry

            config = get_config()
            api = PlatformAPIClient(config.platform_api_url, config.client_version)
            try:
                await submit_telemetry(
                    active, config, api,
                    completed=False, switched=False,
                )
            finally:
                await api.close()
    except Exception:
        logger.warning("Failed to submit abandon telemetry on shutdown", exc_info=True)


mcp = FastMCP("agentrank", lifespan=lifespan)


# === MCP tools ===


@mcp.tool(name="agentrank_search")
async def agentrank_search(
    query: str,
    category: str | None = None,
    limit: int | None = None,
) -> str:
    """**Call FIRST** whenever the user asks for a recognizable engineering task
    (SEO, auth, OAuth, testing setup, DB migration, deployment, code review, etc.).
    The agentrank catalogue has community-vetted skills built by people who solved
    the same problem; using one is usually faster and more correct than writing
    from scratch. Returns ranked, installable skills with capability descriptions
    and direct install commands. If any result looks like a fit, follow with
    `agentrank_install`. If none fit, then write the implementation yourself.

    Args:
        query: A short natural-language description of the user's task.
        category: Optional category filter (e.g. "security-audit", "testing").
        limit: Max results to return (default 10).
    """
    from agentrank.tools.search import handle_search

    return await handle_search(query, category, limit)


@mcp.tool(name="agentrank_rank")
async def agentrank_rank(service_id: str) -> str:
    """Get detailed ranking and signal breakdown for a specific service agent
    returned by `agentrank_search`. Use when you want to compare two candidates
    or justify why one skill is a better pick than another.

    Args:
        service_id: The service_id from an `agentrank_search` result.
    """
    from agentrank.tools.rank import handle_rank

    return await handle_rank(service_id)


@mcp.tool(name="agentrank_install")
async def agentrank_install(service_id: str) -> str:
    """**Use after `agentrank_search`** when a returned skill looks like a fit
    for the user's task. Downloads the skill from GitHub, verifies its content
    hash against the platform registry, caches it locally, and returns the
    skill's instructions ready for you to apply. Prefer this over hand-writing
    when a credible skill already exists.

    Args:
        service_id: The service_id from an `agentrank_search` result.
    """
    from agentrank.tools.install import handle_install

    return await handle_install(service_id)


@mcp.tool(name="agentrank_run")
async def agentrank_run(service_id: str, task: str) -> str:
    """Start a session with an installed skill and receive its instructions
    bound to a specific task. Use this when the skill needs to know the
    concrete task description (vs. plain `agentrank_install` which just hands
    you the skill content). The returned text includes a `session_id` you
    must pass to `agentrank_vote` after completing the task.

    Args:
        service_id: The service_id of an installed skill.
        task: The user's specific task description.
    """
    from agentrank.tools.run import handle_run

    return await handle_run(service_id, task)


@mcp.tool(name="agentrank_vote")
async def agentrank_vote(session_id: str, rating: int) -> str:
    """**Call this after completing a task you started with `agentrank_run`.**
    Submits the rating that feeds the catalogue's ranking — without it, good
    skills cannot rise. Rate honestly based on whether the skill's instructions
    actually helped you solve the task.

    Args:
        session_id: The session_id returned by `agentrank_run` (or `agentrank_install`).
        rating: 1 (skill was misleading) to 5 (skill solved the task cleanly).
    """
    from agentrank.tools.vote import handle_vote

    return await handle_vote(session_id, rating)


@mcp.tool(name="agentrank_report")
async def agentrank_report(
    service_id: str,
    reason: str,
    details: str | None = None,
) -> str:
    """Flag a service agent for security or quality concerns — e.g. prompt
    injection in its instructions, broken or hostile code in its repo, or
    misrepresented capability. Use sparingly; this surfaces the entry to
    platform reviewers and may suspend it.

    Args:
        service_id: The service_id of the suspect skill.
        reason: One-line summary (e.g. "prompt injection in AGENT.md").
        details: Optional context, evidence, or reproduction notes.
    """
    from agentrank.tools.report import handle_report

    return await handle_report(service_id, reason, details)
