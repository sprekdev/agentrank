# agentrank · https://sprek.dev
import io
import json
import tarfile
from pathlib import Path

import httpx
import pytest
import respx

from agentrank.lib.github import (
    compute_code_hash,
    download_service_agent,
    read_service_agent_content,
    verify_code_hash,
)


# === compute_code_hash ===


def test_compute_code_hash_deterministic(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    (tmp_path / "b.txt").write_text("world")
    h1 = compute_code_hash(str(tmp_path))
    h2 = compute_code_hash(str(tmp_path))
    assert h1 == h2
    assert len(h1) == 64  # SHA-256 hex


def test_compute_code_hash_changes_on_modification(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    h1 = compute_code_hash(str(tmp_path))
    (tmp_path / "a.txt").write_text("changed")
    h2 = compute_code_hash(str(tmp_path))
    assert h1 != h2


def test_compute_code_hash_skips_ignored_dirs(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    h1 = compute_code_hash(str(tmp_path))

    # Add files in ignored dirs — hash should not change
    pycache = tmp_path / "__pycache__"
    pycache.mkdir()
    (pycache / "module.pyc").write_bytes(b"\x00\x01")

    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main")

    h2 = compute_code_hash(str(tmp_path))
    assert h1 == h2


# === verify_code_hash ===


def test_verify_code_hash_match(tmp_path):
    (tmp_path / "file.txt").write_text("content")
    expected = compute_code_hash(str(tmp_path))
    assert verify_code_hash(str(tmp_path), expected) is True


def test_verify_code_hash_mismatch(tmp_path):
    (tmp_path / "file.txt").write_text("content")
    assert verify_code_hash(str(tmp_path), "wrong_hash") is False


# === subpath-scoped hashing ===


def test_compute_code_hash_subpath_subset(tmp_path):
    """Subpath hash must equal a whole-repo hash where the other files don't exist."""
    (tmp_path / "skills").mkdir()
    foo = tmp_path / "skills" / "foo"
    foo.mkdir()
    (foo / "SKILL.md").write_text("foo skill body")
    bar = tmp_path / "skills" / "bar"
    bar.mkdir()
    (bar / "SKILL.md").write_text("bar skill body")
    (tmp_path / "README.md").write_text("repo readme")

    # Whole-repo hash sees all three files.
    h_whole = compute_code_hash(str(tmp_path))

    # Subpath hash only sees skills/foo/SKILL.md.
    h_foo = compute_code_hash(str(tmp_path), subpath="skills/foo")
    h_bar = compute_code_hash(str(tmp_path), subpath="skills/bar")

    assert h_whole != h_foo
    assert h_foo != h_bar
    # Re-hashing the same subpath is deterministic.
    assert h_foo == compute_code_hash(str(tmp_path), subpath="skills/foo")


def test_compute_code_hash_subpath_ignores_other_subdirs(tmp_path):
    """Adding files outside the subpath must not change the subpath's hash."""
    foo = tmp_path / "skills" / "foo"
    foo.mkdir(parents=True)
    (foo / "SKILL.md").write_text("foo body")

    h1 = compute_code_hash(str(tmp_path), subpath="skills/foo")

    # Add unrelated content elsewhere.
    bar = tmp_path / "skills" / "bar"
    bar.mkdir()
    (bar / "SKILL.md").write_text("bar body")
    (tmp_path / "NEW.md").write_text("new top-level file")

    h2 = compute_code_hash(str(tmp_path), subpath="skills/foo")
    assert h1 == h2


def test_compute_code_hash_subpath_paths_relative_to_root(tmp_path):
    """Paths in the digest must stay relative to root, so a subpath hash
    is the deterministic subset of the whole-repo hash that would result
    if only the subpath files existed."""
    foo = tmp_path / "skills" / "foo"
    foo.mkdir(parents=True)
    (foo / "SKILL.md").write_text("foo body")

    # Subpath hash on the real repo.
    h_subpath = compute_code_hash(str(tmp_path), subpath="skills/foo")

    # Whole-repo hash on a repo that ONLY contains skills/foo/SKILL.md.
    other = tmp_path.parent / "isolated"
    other.mkdir()
    iso = other / "skills" / "foo"
    iso.mkdir(parents=True)
    (iso / "SKILL.md").write_text("foo body")
    h_isolated = compute_code_hash(str(other))

    assert h_subpath == h_isolated


def test_compute_code_hash_subpath_invalid_rejected(tmp_path):
    (tmp_path / "x.txt").write_text("x")
    import pytest as _pt
    with _pt.raises(ValueError):
        compute_code_hash(str(tmp_path), subpath="../escape")
    with _pt.raises(ValueError):
        compute_code_hash(str(tmp_path), subpath="/abs/path")
    with _pt.raises(ValueError):
        compute_code_hash(str(tmp_path), subpath="nonexistent")


def test_verify_code_hash_with_subpath(tmp_path):
    foo = tmp_path / "skills" / "foo"
    foo.mkdir(parents=True)
    (foo / "SKILL.md").write_text("foo body")
    # Add a sibling file outside the subpath so whole-repo hash differs.
    (tmp_path / "README.md").write_text("repo readme")

    expected = compute_code_hash(str(tmp_path), subpath="skills/foo")
    assert verify_code_hash(str(tmp_path), expected, subpath="skills/foo") is True
    # Verifying the subpath-scoped hash against the whole repo MUST fail —
    # otherwise hash integrity is broken.
    assert verify_code_hash(str(tmp_path), expected, subpath=None) is False


# === download_service_agent ===


def _make_tarball(repo_name: str, sha: str, files: dict[str, str]) -> bytes:
    """Create a GitHub-style tarball in memory."""
    buf = io.BytesIO()
    root_prefix = f"{repo_name}-{sha}"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        # Add root directory
        info = tarfile.TarInfo(name=root_prefix)
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
        # Add files
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name=f"{root_prefix}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@respx.mock
@pytest.mark.asyncio
async def test_download_service_agent(tmp_path):
    sha = "abc12345deadbeef"
    tarball = _make_tarball("myrepo", sha, {"AGENT.md": "# Instructions"})

    respx.get(f"https://github.com/owner/myrepo/archive/{sha}.tar.gz").mock(
        return_value=httpx.Response(200, content=tarball)
    )

    path = await download_service_agent(
        "https://github.com/owner/myrepo", sha, str(tmp_path)
    )

    assert Path(path).exists()
    assert (Path(path) / "AGENT.md").read_text() == "# Instructions"


@respx.mock
@pytest.mark.asyncio
async def test_download_service_agent_cache_hit(tmp_path):
    sha = "abc12345deadbeef"
    cached = tmp_path / f"owner_myrepo_{sha[:8]}"
    cached.mkdir()
    (cached / "AGENT.md").write_text("cached content")

    # No HTTP mock needed — should not make a request
    path = await download_service_agent(
        "https://github.com/owner/myrepo", sha, str(tmp_path)
    )

    assert path == str(cached)
    assert (Path(path) / "AGENT.md").read_text() == "cached content"


# === read_service_agent_content ===


def test_read_agent_md_priority(tmp_path):
    (tmp_path / "AGENT.md").write_text("agent instructions")
    (tmp_path / "README.md").write_text("readme content")
    assert read_service_agent_content(str(tmp_path)) == "agent instructions"


def test_read_readme_fallback(tmp_path):
    (tmp_path / "README.md").write_text("readme content")
    assert read_service_agent_content(str(tmp_path)) == "readme content"


def test_read_manifest_json_routing(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"instructions_file": "docs/instructions.md"})
    )
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "instructions.md").write_text("manifest instructions")
    assert read_service_agent_content(str(tmp_path)) == "manifest instructions"


def test_read_no_files_lists_directory(tmp_path):
    (tmp_path / "some_script.py").write_text("print('hi')")
    (tmp_path / "config.yaml").write_text("key: value")
    result = read_service_agent_content(str(tmp_path))
    assert "No instruction file found" in result
    assert "config.yaml" in result
    assert "some_script.py" in result


def test_read_truncation(tmp_path):
    (tmp_path / "AGENT.md").write_text("x" * 200_000)
    result = read_service_agent_content(str(tmp_path))
    assert len(result) < 200_000
    assert "[Content truncated" in result
