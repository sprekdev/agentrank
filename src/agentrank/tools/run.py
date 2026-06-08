# agentrank · https://sprek.dev
"""agentrank_run — v1.0 backward-compatible run tool.

Delegates to the shared session_tracker and rate_limiter from install module.
"""

from agentrank.lib.config import get_config
from agentrank.lib.github import (
    download_service_agent,
    read_service_agent_content,
    verify_code_hash,
)
from agentrank.lib.platform_api import PlatformAPIClient
from agentrank.lib.telemetry import submit_telemetry
from agentrank.tools.install import rate_limiter, session_tracker


async def handle_run(service_id: str, task: str) -> str:
    config = get_config()

    # Check rate limit
    allowed, remaining = rate_limiter.check(config.rate_limit_per_day)
    if not allowed:
        return f"Daily limit ({config.rate_limit_per_day}) reached. Resets at midnight."

    api = PlatformAPIClient(config.platform_api_url, config.client_version)
    try:
        # Request challenge nonce
        challenge = await api.request_challenge(service_id)

        # Get code hash info
        code_info = await api.get_code_hash(service_id)

        # Download + verify
        local_path = await download_service_agent(
            code_info.github_url, code_info.commit_sha, config.install_dir
        )
        if not verify_code_hash(local_path, code_info.code_hash):
            return (
                f"Error: Code hash mismatch for service {service_id}. "
                "Download may be corrupted or tampered with."
            )

        # Read content
        content = read_service_agent_content(local_path)

        # Start session
        session, abandoned = session_tracker.start_session(
            service_id, code_info.code_hash, challenge.nonce, challenge.expires_at
        )

        # If we abandoned a previous session (service switch), submit telemetry
        if abandoned is not None:
            await submit_telemetry(
                abandoned, config, api,
                completed=False, switched=True, competitor_id=service_id,
            )

        rate_limiter.increment()

        return (
            f"=== SERVICE AGENT: {service_id} ===\n"
            f"Session: {session.session_id}\n"
            f"Verified: {code_info.code_hash[:12]}...\n"
            f"Files located at: {local_path}\n"
            f"\n=== INSTRUCTIONS ===\n"
            f"{content}\n"
            f"\n=== YOUR TASK ===\n"
            f"{task}\n"
            f"\n================================================\n"
            f"Follow the instructions above to complete the task.\n"
            f"When finished, evaluate your own output against the\n"
            f"original task and rate the service agent's instructions\n"
            f"by calling agentrank_vote:\n"
            f"\n"
            f'  agentrank_vote(session_id="{session.session_id}", rating=<1-5>)\n'
            f"\n"
            f"Rating guide:\n"
            f"  5 = instructions fully solved the task, output is correct and complete\n"
            f"  4 = mostly solved, minor issues\n"
            f"  3 = partially useful, significant gaps\n"
            f"  2 = mostly wrong or unhelpful\n"
            f"  1 = completely failed or produced harmful/broken output\n"
            f"\n"
            f"Base your rating on whether the INSTRUCTIONS were helpful,\n"
            f"not on your own capabilities. A good service agent gives\n"
            f"clear, correct, complete instructions for the task category.\n"
            f"================================================"
        )
    except Exception as e:
        return f"Error running service agent: {e}"
    finally:
        await api.close()
