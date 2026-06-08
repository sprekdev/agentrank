# agentrank · https://sprek.dev
import io
import tarfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from agentrank.lib.github import compute_code_hash
from agentrank.tools.install import handle_install

API_URL = "https://api.sprek.dev"
NONCE_FUTURE = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()


@pytest.fixture(autouse=True)
def _reset_shared_state():
    from agentrank.tools.install import rate_limiter, session_tracker
    session_tracker._active = None
    rate_limiter._count = 0
    yield


def _make_tarball(repo_name: str, sha: str, files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    root_prefix = f"{repo_name}-{sha}"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name=root_prefix)
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name=f"{root_prefix}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@respx.mock
@pytest.mark.asyncio
async def test_install_success(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path))
    sha = "abc12345deadbeef"

    # First, create tarball and compute its hash to match
    tarball = _make_tarball("myrepo", sha, {"AGENT.md": "# Hello"})
    # Extract to a temp location to compute hash
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        import tarfile as tf

        with tf.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
            members = tar.getmembers()
            root_prefix = members[0].name + "/"
            for member in members:
                if member.name == root_prefix.rstrip("/"):
                    continue
                member.name = member.name[len(root_prefix):]
                if not member.name:
                    continue
                tar.extract(member, td, filter="data")
        expected_hash = compute_code_hash(td)

    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "n1", "expires_at": NONCE_FUTURE})
    )
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(
            200,
            json={
                "code_hash": expected_hash,
                "github_url": "https://github.com/owner/myrepo",
                "commit_sha": sha,
            },
        )
    )
    respx.get(f"https://github.com/owner/myrepo/archive/{sha}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball)
    )

    result = await handle_install("svc-1")
    assert "=== SERVICE AGENT: svc-1 ===" in result
    assert "VERIFIED" in result
    assert "AGENT.md" in result
    assert "agentrank_vote" in result


@respx.mock
@pytest.mark.asyncio
async def test_install_hash_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTRANK_INSTALL_DIR", str(tmp_path))
    sha = "abc12345deadbeef"
    tarball = _make_tarball("myrepo", sha, {"AGENT.md": "# Hello"})

    respx.post(f"{API_URL}/v1/challenges/request").mock(
        return_value=httpx.Response(200, json={"nonce": "n1", "expires_at": NONCE_FUTURE})
    )
    respx.get(f"{API_URL}/v1/services/svc-1/code-hash").mock(
        return_value=httpx.Response(
            200,
            json={
                "code_hash": "wrong_hash_value",
                "github_url": "https://github.com/owner/myrepo",
                "commit_sha": sha,
            },
        )
    )
    respx.get(f"https://github.com/owner/myrepo/archive/{sha}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball)
    )

    result = await handle_install("svc-1")
    assert "Error: Code hash mismatch" in result
    assert "deleted for safety" in result
    # Verify directory was cleaned up
    from pathlib import Path

    install_dir = tmp_path / f"owner_myrepo_{sha[:8]}"
    assert not install_dir.exists()
