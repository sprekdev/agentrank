# agentrank · https://sprek.dev
from agentrank.lib import ssh_signing
from agentrank.lib.antispoof import is_nonce_expired
from agentrank.lib.config import get_config
from agentrank.lib.platform_api import PlatformAPIClient
from agentrank.lib.telemetry import _device_fingerprint, submit_telemetry
from agentrank.models import VotePayload


async def handle_vote(
    session_id: str,
    rating: int,
) -> str:
    if rating < 1 or rating > 5:
        return f"Invalid rating: {rating}. Must be between 1 and 5."

    # Import here to access the shared session_tracker from install module
    from agentrank.tools.install import session_tracker

    active = session_tracker.get_active()
    if active is None or active.session_id != session_id:
        return f"No active session with ID {session_id}."

    config = get_config()
    api = PlatformAPIClient(config.platform_api_url, config.client_version)

    try:
        # Refresh nonce once if expired; both vote and telemetry reuse it.
        if is_nonce_expired(active.nonce_expires_at):
            challenge = await api.request_challenge(active.service_id)
            active.nonce = challenge.nonce
            active.nonce_expires_at = challenge.expires_at

        device_fp = _device_fingerprint()

        # Vote and telemetry are independent: one failure must not suppress the other.
        vote_status, tier = await _try_submit_vote(
            api, active, rating, config, device_fp
        )
        telem_status = await _try_submit_telemetry(api, active, config)

        service_id = active.service_id
        session_tracker.end_session()

        return (
            f"Rated service {service_id}: {rating}/5 stars.\n"
            f"Tier: {tier}\n"
            f"Vote: {vote_status}\n"
            f"Telemetry: {telem_status}\n"
            f"Session {session_id} closed."
        )
    finally:
        await api.close()


def _build_vote_payload(
    active,
    rating: int,
    config,
    device_fp: str,
) -> tuple[VotePayload, str]:
    """Construct the vote payload, electing Tier-2 (SSH signature) when possible.

    Tier-2 requires both AGENTRANK_GITHUB_ACCOUNT and a readable, GitHub-
    compatible SSH key on disk. Either missing → Tier-1 (anonymous). The
    backend independently verifies the signature against the user's
    GitHub-registered public keys; what the client reports here is just
    a hint.

    Returns (payload, tier_label) where tier_label is "POWER USER" or
    "ANONYMOUS" — surfaced in the user-visible response so the agent /
    user can tell which tier their vote landed in.
    """
    base = VotePayload(
        service_id=active.service_id,
        rating=rating,
        github_account=config.github_account or None,
        device_fingerprint=device_fp,
        session_id=active.session_id,
        challenge_nonce=active.nonce,
        client_version=config.client_version,
        verification_method="anonymous",
    )
    if not config.github_account:
        return base, "ANONYMOUS"

    key = ssh_signing.find_signing_key()
    if key is None:
        return base, "ANONYMOUS"

    subject = ssh_signing.vote_subject(
        active.service_id,
        active.session_id,
        rating,
        active.nonce,
    )
    signature = ssh_signing.sign_vote(subject, key)
    if signature is None:
        return base, "ANONYMOUS"

    return (
        base.model_copy(update={
            "verification_method": "ssh_signature",
            "ssh_signature": signature,
            "ssh_signature_subject": subject,
        }),
        "POWER USER",
    )


async def _try_submit_vote(
    api: PlatformAPIClient,
    active,
    rating: int,
    config,
    device_fp: str,
) -> tuple[str, str]:
    """Submit a vote and report (status_string, tier_label)."""
    vote, tier = _build_vote_payload(active, rating, config, device_fp)
    try:
        accepted = await api.submit_vote(vote)
        return ("ok" if accepted else "rejected by server"), tier
    except Exception as e:
        return f"failed ({e})", tier


async def _try_submit_telemetry(
    api: PlatformAPIClient,
    active,
    config,
) -> str:
    try:
        accepted = await submit_telemetry(
            active, config, api,
            completed=True, switched=False,
        )
        return "ok" if accepted else "rejected by server"
    except Exception as e:
        return f"failed ({e})"
