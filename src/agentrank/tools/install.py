# agentrank · https://sprek.dev
"""agentrank_install — Download, verify, and prepare a service agent for local execution.

Mode A: Download code from GitHub, verify hash against platform registry,
read service agent content, and return instructions with security summary.
"""

import shutil
from pathlib import Path

from agentrank.lib.antispoof import RateLimiter
from agentrank.lib.config import get_config
from agentrank.lib.github import (
    download_service_agent,
    read_service_agent_content,
    verify_code_hash,
)
from agentrank.lib.platform_api import PlatformAPIClient
from agentrank.lib.session import SessionTracker
from agentrank.lib.telemetry import submit_telemetry

# Module-level shared state (also used by vote tool)
session_tracker = SessionTracker()
rate_limiter = RateLimiter()


async def handle_install(service_id: str) -> str:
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

        # Download the full repo tarball. When subpath is set we still
        # download the whole archive — verification + content reading then
        # scope to the subdirectory.
        local_path = await download_service_agent(
            code_info.github_url, code_info.commit_sha, config.install_dir
        )

        # Verify hash. If subpath is set, we hash only that subtree (paths
        # in the digest remain relative to local_path, matching the importer).
        if not verify_code_hash(local_path, code_info.code_hash, subpath=code_info.subpath):
            shutil.rmtree(local_path)
            return (
                f"Error: Code hash mismatch for service {service_id}.\n"
                f"Expected: {code_info.code_hash}\n"
                "The downloaded files have been deleted for safety."
            )

        # Scope subsequent operations (content read, file listing) to the
        # subpath if set — the user only cares about that one skill, not
        # the whole catalog.
        scoped_path = local_path
        if code_info.subpath:
            scoped_path = str(Path(local_path) / code_info.subpath)

        # Read content
        content = read_service_agent_content(scoped_path)

        # File listing
        files = sorted(
            str(f.relative_to(Path(scoped_path)).as_posix())
            for f in Path(scoped_path).rglob("*")
            if f.is_file()
        )
        file_listing = "\n".join(f"  - {f}" for f in files)

        # Start session (for telemetry tracking)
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
            f"Files located at: {scoped_path}\n"
            f"\n--- Security Summary ---\n"
            f"  Code hash: VERIFIED against platform registry\n"
            f"  Commit: {code_info.commit_sha[:12]}\n"
            f"  Source: {code_info.github_url}\n"
            f"  Recommended permission mode: default\n"
            f"\n--- Files ---\n"
            f"{file_listing}\n"
            f"\n=== INSTRUCTIONS ===\n"
            f"{content}\n"
            f"\n================================================\n"
            f"Follow the instructions above to complete your task.\n"
            f"When finished, rate the service agent by calling agentrank_vote:\n"
            f"\n"
            f'  agentrank_vote(session_id="{session.session_id}", rating=<1-5>)\n'
            f"\n"
            f"Rating guide:\n"
            f"  5 = instructions fully solved the task, output is correct and complete\n"
            f"  4 = mostly solved, minor issues\n"
            f"  3 = partially useful, significant gaps\n"
            f"  2 = mostly wrong or unhelpful\n"
            f"  1 = completely failed or produced harmful/broken output\n"
            f"================================================"
        )
    except Exception as e:
        return f"Error installing service agent: {e}"
    finally:
        await api.close()
