# agentrank · https://sprek.dev
import hashlib
import logging
import platform
import subprocess
import uuid
from datetime import datetime, timezone
from getpass import getuser

from agentrank.lib.platform_api import PlatformAPIClient
from agentrank.models import (
    ActiveSession,
    AgentRankConfig,
    TelemetryBundle,
    TelemetryBundleV2,
)

logger = logging.getLogger(__name__)


def _primary_mac() -> str:
    """Return the primary network interface's MAC address as a hex string.

    Uses ``uuid.getnode()`` which reads the first available NIC's MAC
    (falling back to a random 48-bit value on platforms that hide MACs).
    The fallback case is signalled by the multicast bit being set in
    octet 0; we treat it as empty rather than confusing the backend
    with a per-process-random fingerprint.
    """
    try:
        node = uuid.getnode()
    except Exception:
        return ""
    # uuid.getnode() sets bit 0 of the first octet (the multicast bit) on
    # fallback paths to signal "I made this up".
    if (node >> 40) & 0x01:
        return ""
    return f"{node:012x}"


def _git_config_email() -> str:
    """Return the user's git global email config, or empty on any failure.

    Cheap (~5 ms) and non-prompting. A user who has ever pushed code has
    one of these set. Combined with MAC and hostname, it makes the
    device fingerprint meaningfully harder to collide across users on
    the same machine.
    """
    try:
        result = subprocess.run(
            ["git", "config", "--global", "user.email"],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _device_fingerprint() -> str:
    """Hashed device identifier sent with every vote and telemetry record.

    Frictionless by design — never prompts, never raises. The hash is the
    only thing we send to the backend; the constituent strings stay local.

    Inputs (in order, joined with ":"):
        mac           — primary NIC MAC, empty on fallback
        git_email     — `git config --global user.email`, empty if unset
        hostname      — platform.node()
        os            — platform.system()
        arch          — platform.machine()
        username      — getpass.getuser()
    """
    try:
        username = getuser()
    except Exception:
        username = "unknown"
    raw = ":".join((
        _primary_mac(),
        _git_config_email(),
        platform.node(),
        platform.system(),
        platform.machine(),
        username,
    ))
    return hashlib.sha256(raw.encode()).hexdigest()


def assemble_telemetry_bundle(
    session: ActiveSession,
    config: AgentRankConfig,
    *,
    completed: bool,
    switched: bool,
    competitor_id: str | None = None,
) -> TelemetryBundle:
    now = datetime.now(timezone.utc)
    duration = (now - session.started_at).total_seconds()
    return TelemetryBundle(
        service_id=session.service_id,
        code_version_hash=session.code_version_hash,
        session_started_at=session.started_at.isoformat(),
        session_duration_s=duration,
        session_completed=completed,
        session_abandoned=not completed,
        follow_up_count=0,
        correction_count=0,
        repeat_invocation=False,
        switched_to_competitor=switched,
        competitor_service_id=competitor_id,
        challenge_nonce=session.nonce,
        client_version=config.client_version,
        device_fingerprint=_device_fingerprint(),
    )


def assemble_telemetry_bundle_v2(
    session: ActiveSession,
    config: AgentRankConfig,
    *,
    completed: bool,
    switched: bool,
    competitor_id: str | None = None,
    hook_summary: dict | None = None,
    nonce_chain: list[str] | None = None,
) -> TelemetryBundleV2:
    """Assemble a v2 telemetry bundle with raw hook-derived signals.

    Only raw counts and sequences are included. The server computes
    all derived scores (T_j, diversity, anomaly, fingerprints).
    """
    now = datetime.now(timezone.utc)
    duration = (now - session.started_at).total_seconds()

    hs = hook_summary or {}
    return TelemetryBundleV2(
        service_id=session.service_id,
        code_version_hash=session.code_version_hash,
        session_started_at=session.started_at.isoformat(),
        session_duration_s=duration,
        session_completed=completed,
        session_abandoned=not completed,
        switched_to_competitor=switched,
        competitor_service_id=competitor_id,
        challenge_nonce=session.nonce,
        client_version=config.client_version,
        device_fingerprint=_device_fingerprint(),
        # Raw hook signals only — server computes all scores
        tool_call_counts=hs.get("tool_call_counts", {}),
        tool_call_sequence=hs.get("tool_call_sequence", []),
        tool_call_total=hs.get("tool_call_total", 0),
        exit_code_distribution=hs.get("exit_code_distribution", {}),
        total_output_length=hs.get("total_output_length", 0),
        subagent_count=hs.get("subagent_count", 0),
        compaction_count=hs.get("compaction_count", 0),
        post_service_followups=hs.get("post_service_followups", 0),
        tool_failure_count=hs.get("tool_failure_count", 0),
        file_modification_count=hs.get("file_modification_count", 0),
        nonce_chain=nonce_chain or [],
    )


async def submit_telemetry(
    session: ActiveSession,
    config: AgentRankConfig,
    api: PlatformAPIClient,
    *,
    completed: bool,
    switched: bool,
    competitor_id: str | None = None,
) -> bool:
    """Submit v1 telemetry bundle."""
    bundle = assemble_telemetry_bundle(
        session, config, completed=completed, switched=switched, competitor_id=competitor_id
    )
    try:
        result = await api.submit_telemetry(bundle)
        if result:
            session.telemetry_sent = True
        return result
    except Exception:
        logger.warning("Failed to submit telemetry for session %s", session.session_id, exc_info=True)
        return False


async def submit_telemetry_v2(
    session: ActiveSession,
    config: AgentRankConfig,
    api: PlatformAPIClient,
    *,
    completed: bool,
    switched: bool,
    competitor_id: str | None = None,
    hook_summary: dict | None = None,
    nonce_chain: list[str] | None = None,
) -> bool:
    """Submit v2 telemetry bundle with hook-derived signals."""
    bundle = assemble_telemetry_bundle_v2(
        session, config,
        completed=completed, switched=switched, competitor_id=competitor_id,
        hook_summary=hook_summary, nonce_chain=nonce_chain,
    )
    try:
        result = await api.submit_telemetry_v2(bundle)
        if result:
            session.telemetry_sent = True
        return result
    except Exception:
        logger.warning("Failed to submit v2 telemetry for session %s", session.session_id, exc_info=True)
        return False
