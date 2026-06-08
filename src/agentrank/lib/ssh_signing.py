# agentrank · https://sprek.dev
"""SSH-key signing for Tier-2 (power-user) votes.

The client signs a deterministic vote subject with the user's local SSH
key via ``ssh-keygen -Y sign``; the backend independently verifies the
signature against the user's GitHub-registered public keys. The private
key never leaves the machine, no token transits, and the signature is
namespace-bound so it can't be replayed against any other agentrank
surface or any non-agentrank GitHub feature.

Every function in this module is best-effort: a missing key, a missing
ssh-keygen, a permission error, anything — returns None / no-ops. The
vote tool reads the absence and falls back to Tier-1 anonymous voting.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

# Namespace used in both the sign and verify steps. Must match the value
# the platform side passes to `ssh-keygen -Y verify -n agentrank-vote`.
SIG_NAMESPACE = "agentrank-vote"

# Preferred key order: ed25519 first (modern, short, fast), then ECDSA,
# then RSA. Mirrors the order most GitHub-pushed setups use.
_DEFAULT_KEY_CANDIDATES = (
    "id_ed25519",
    "id_ecdsa",
    "id_rsa",
)


def vote_subject(
    service_id: str,
    session_id: str,
    rating: int,
    challenge_nonce: str,
) -> str:
    """Return the canonical string the client signs for a vote.

    Deterministic over the vote intent + the server-issued nonce so a
    captured signature cannot be replayed against a different
    (service, session, rating) tuple. The backend reconstructs this
    string from the vote payload before verifying.
    """
    return f"{SIG_NAMESPACE}:{service_id}:{session_id}:{rating}:{challenge_nonce}"


def find_signing_key() -> Path | None:
    """Locate the user's preferred SSH private key, or None if no usable one.

    Walks the candidate list in priority order and returns the first key
    that exists and is readable. Public key (``.pub``) must also exist —
    ``ssh-keygen -Y sign`` needs both halves of the keypair.
    """
    ssh_dir = Path.home() / ".ssh"
    if not ssh_dir.is_dir():
        return None
    for name in _DEFAULT_KEY_CANDIDATES:
        private = ssh_dir / name
        public = ssh_dir / f"{name}.pub"
        if private.is_file() and public.is_file():
            try:
                # Touch the private key just to confirm we can read it; if
                # the file exists but is mode 0600 owned by someone else
                # we want to fail silently rather than crash later.
                private.read_bytes()
                return private
            except OSError:
                continue
    return None


def sign_vote(subject: str, key_path: Path) -> str | None:
    """Sign ``subject`` with the SSH key at ``key_path``.

    Returns the armored OpenSSH signature string on success, None on any
    failure (missing ssh-keygen, key requires passphrase, permission
    denied, etc.). Never raises — the vote path falls back to anonymous
    if this returns None.
    """
    try:
        result = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "sign",
                "-n",
                SIG_NAMESPACE,
                "-f",
                str(key_path),
            ],
            input=subject,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None

    if result.returncode != 0:
        return None
    sig = result.stdout.strip()
    # A valid armored sig starts with this marker; reject anything that
    # doesn't so we don't ship garbage to the backend.
    if not sig.startswith("-----BEGIN SSH SIGNATURE-----"):
        return None
    return sig
