# agentrank · https://sprek.dev
"""Unit tests for the two-tier vote-payload builder in tools/vote.py."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from agentrank.models import ActiveSession, AgentRankConfig
from agentrank.tools.vote import _build_vote_payload


def _active() -> ActiveSession:
    return ActiveSession(
        session_id="sess-1",
        service_id="svc-1",
        code_version_hash="0" * 64,
        started_at=datetime.now(timezone.utc),
        nonce="nonce-123",
        nonce_expires_at=(
            datetime.now(timezone.utc) + timedelta(hours=1)
        ).isoformat(),
    )


def _config(github_account: str | None) -> AgentRankConfig:
    return AgentRankConfig(github_account=github_account)


# === Tier-1: anonymous fallbacks ===

def test_anonymous_when_no_github_account():
    active = _active()
    payload, tier = _build_vote_payload(active, 4, _config(None), device_fp="fp")

    assert tier == "ANONYMOUS"
    assert payload.verification_method == "anonymous"
    assert payload.ssh_signature is None
    assert payload.ssh_signature_subject is None
    assert payload.github_account is None


def test_anonymous_when_github_account_set_but_no_ssh_key():
    active = _active()
    with patch("agentrank.lib.ssh_signing.find_signing_key", return_value=None):
        payload, tier = _build_vote_payload(
            active, 4, _config("alice"), device_fp="fp"
        )

    assert tier == "ANONYMOUS"
    assert payload.verification_method == "anonymous"
    # github_account is still propagated for backend's per-account rate limits,
    # but the absence of a signature means the server treats it as Tier-1.
    assert payload.github_account == "alice"


def test_anonymous_when_signing_fails_silently():
    """A broken keychain / passphrase-protected key must fall back, not raise."""
    active = _active()
    fake_key = Path("/fake/id_ed25519")
    with patch(
        "agentrank.lib.ssh_signing.find_signing_key", return_value=fake_key
    ), patch(
        "agentrank.lib.ssh_signing.sign_vote", return_value=None
    ):
        payload, tier = _build_vote_payload(
            active, 5, _config("alice"), device_fp="fp"
        )

    assert tier == "ANONYMOUS"
    assert payload.verification_method == "anonymous"
    assert payload.ssh_signature is None


# === Tier-2: full SSH-signed payload ===

def test_power_user_payload_when_account_and_key_present():
    active = _active()
    fake_key = Path("/fake/id_ed25519")
    armored = "-----BEGIN SSH SIGNATURE-----\nblob\n-----END SSH SIGNATURE-----"

    with patch(
        "agentrank.lib.ssh_signing.find_signing_key", return_value=fake_key
    ), patch(
        "agentrank.lib.ssh_signing.sign_vote", return_value=armored
    ) as mock_sign:
        payload, tier = _build_vote_payload(
            active, 3, _config("alice"), device_fp="fp"
        )

    assert tier == "POWER USER"
    assert payload.verification_method == "ssh_signature"
    assert payload.ssh_signature == armored
    # Subject must be exactly the canonical form so backend can reconstruct.
    assert payload.ssh_signature_subject == (
        "agentrank-vote:svc-1:sess-1:3:nonce-123"
    )
    assert payload.github_account == "alice"

    # sign_vote was passed the canonical subject + the key path.
    args, _ = mock_sign.call_args
    assert args[0] == "agentrank-vote:svc-1:sess-1:3:nonce-123"
    assert args[1] == fake_key
