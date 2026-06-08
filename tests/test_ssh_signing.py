# agentrank · https://sprek.dev
"""Unit tests for the SSH-signing helper used by Tier-2 power-user votes."""

import subprocess
from pathlib import Path
from unittest.mock import patch

from agentrank.lib import ssh_signing


# === vote_subject ===

def test_vote_subject_is_deterministic_and_namespaced():
    subject = ssh_signing.vote_subject(
        "svc-1", "sess-abc", 4, "nonce-xyz"
    )
    assert subject == "agentrank-vote:svc-1:sess-abc:4:nonce-xyz"
    # Different inputs MUST produce different subjects so a captured
    # signature cannot be replayed against a different vote intent.
    assert subject != ssh_signing.vote_subject("svc-1", "sess-abc", 5, "nonce-xyz")
    assert subject != ssh_signing.vote_subject("svc-2", "sess-abc", 4, "nonce-xyz")


# === find_signing_key ===

def test_find_signing_key_returns_none_when_no_ssh_dir(tmp_path):
    with patch.object(ssh_signing.Path, "home", lambda: tmp_path):
        assert ssh_signing.find_signing_key() is None


def test_find_signing_key_returns_first_present_keypair(tmp_path):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    # Only id_ed25519 + .pub on disk; helper should pick it over absent rsa.
    (ssh_dir / "id_ed25519").write_text("PRIVATE_KEY_BYTES")
    (ssh_dir / "id_ed25519.pub").write_text("ssh-ed25519 AAAA...")

    with patch.object(ssh_signing.Path, "home", lambda: tmp_path):
        key = ssh_signing.find_signing_key()

    assert key is not None
    assert key.name == "id_ed25519"


def test_find_signing_key_skips_keys_missing_their_pub_half(tmp_path):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    # Private without .pub — unusable for ssh-keygen -Y sign.
    (ssh_dir / "id_ed25519").write_text("PRIVATE")
    # Fully present RSA pair as fallback.
    (ssh_dir / "id_rsa").write_text("RSA_PRIVATE")
    (ssh_dir / "id_rsa.pub").write_text("ssh-rsa AAAA...")

    with patch.object(ssh_signing.Path, "home", lambda: tmp_path):
        key = ssh_signing.find_signing_key()

    assert key is not None
    assert key.name == "id_rsa"


# === sign_vote ===

ARMORED_OK = "-----BEGIN SSH SIGNATURE-----\nbase64stuff\n-----END SSH SIGNATURE-----\n"


def test_sign_vote_returns_signature_on_success():
    fake_result = subprocess.CompletedProcess(
        args=[], returncode=0, stdout=ARMORED_OK, stderr=""
    )
    with patch.object(subprocess, "run", return_value=fake_result) as mock_run:
        sig = ssh_signing.sign_vote("agentrank-vote:svc-1:sess:5:nonce", Path("/k"))

    assert sig is not None
    assert sig.startswith("-----BEGIN SSH SIGNATURE-----")
    # Confirm we invoked ssh-keygen with the right namespace and key.
    call = mock_run.call_args
    cmd = call.args[0]
    assert "ssh-keygen" in cmd[0]
    assert "-n" in cmd and "agentrank-vote" in cmd
    assert "-f" in cmd and "/k" in cmd


def test_sign_vote_returns_none_on_nonzero_exit():
    fake_result = subprocess.CompletedProcess(
        args=[], returncode=1, stdout="", stderr="bad passphrase"
    )
    with patch.object(subprocess, "run", return_value=fake_result):
        assert ssh_signing.sign_vote("subject", Path("/k")) is None


def test_sign_vote_returns_none_on_ssh_keygen_missing():
    with patch.object(subprocess, "run", side_effect=FileNotFoundError):
        assert ssh_signing.sign_vote("subject", Path("/k")) is None


def test_sign_vote_returns_none_on_timeout():
    with patch.object(
        subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="ssh-keygen", timeout=5)
    ):
        assert ssh_signing.sign_vote("subject", Path("/k")) is None


def test_sign_vote_rejects_garbage_stdout():
    """ssh-keygen returning code 0 but garbage output must not be shipped."""
    fake_result = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="not-a-signature", stderr=""
    )
    with patch.object(subprocess, "run", return_value=fake_result):
        assert ssh_signing.sign_vote("subject", Path("/k")) is None
