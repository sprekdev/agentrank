# agentrank · https://sprek.dev
from agentrank.lib.config import get_config
from agentrank.lib.platform_api import PlatformAPIClient, PlatformAPIError


async def handle_search(
    query: str,
    category: str | None = None,
    limit: int | None = None,
) -> str:
    config = get_config()
    api = PlatformAPIClient(config.platform_api_url, config.client_version)

    try:
        response = await api.search_services(query, category, limit or 10)
    except PlatformAPIError as e:
        return f"Search failed: {e.response_body} (status {e.status_code})"
    except Exception as e:
        return f"Search failed: {e}"
    finally:
        await api.close()

    results = response.results
    close_matches = response.close_matches

    if not results and not close_matches:
        msg = f'No service agents found for "{query}".'
        if category:
            msg += " Try a broader query or a different category."
        else:
            msg += " Try a broader or different query."
        return msg

    def _fmt_result(i: int, r) -> str:
        # Lead with the install command so the agent's cheapest next action is
        # immediately visible — the goal is to make picking a skill faster than
        # writing the implementation from scratch.
        s = r.signal_breakdown
        repo = r.github_url.rstrip("/").split("/")[-1] or r.service_id
        head = f"{i}. agentrank_install {r.service_id}"
        body = (
            f"   {repo}: {r.capability_desc}\n"
            f"   Category: {r.category} · Tier {r.tier} · "
            f"Score {r.composite_score} (confidence {r.confidence})\n"
            f"   Usage: {r.total_sessions} sessions, {r.total_votes} votes · "
            f"Signals: benchmark={s.benchmark}, votes={s.votes}, "
            f"telemetry={s.telemetry}, preference={s.preference}, github={s.github}"
        )
        if r.match_score is not None:
            body += f"\n   Match score: {r.match_score:.3f}"
        return head + "\n" + body

    lines: list[str] = []
    if results:
        lines.append(
            f'Found {len(results)} service agents for "{query}". '
            "Pick the best fit and run its agentrank_install line below."
        )
        lines.append("")
        for i, r in enumerate(results, 1):
            lines.append(_fmt_result(i, r))
            lines.append("")
    else:
        lines.append(
            f'No strict matches for "{query}". Close matches below — install one only if it'
            " actually fits the task, otherwise implement manually."
        )
        lines.append("")

    if close_matches:
        lines.append(
            f"--- Close matches ({len(close_matches)}) — install only if a real fit ---"
        )
        lines.append("")
        for i, r in enumerate(close_matches, 1):
            lines.append(_fmt_result(i, r))
            lines.append("")

    if results:
        lines.append(
            "After installing and completing the task, call agentrank_vote with the"
            " session_id so the catalogue learns from your outcome."
        )
    else:
        lines.append(
            "If none of these fit, write the implementation yourself and tell the user."
        )
    return "\n".join(lines).rstrip() + "\n"
