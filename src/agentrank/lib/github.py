# agentrank · https://sprek.dev
import hashlib
import json
import tarfile
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import httpx

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".DS_Store"}
MAX_CONTENT_CHARS = 100_000


async def download_service_agent(
    github_url: str, commit_sha: str, install_dir: str
) -> str:
    parsed = urlparse(github_url)
    parts = parsed.path.strip("/").split("/")
    owner, repo = parts[0], parts[1]

    local_path = Path(install_dir) / f"{owner}_{repo}_{commit_sha[:8]}"

    if local_path.exists() and any(local_path.iterdir()):
        return str(local_path)

    tarball_url = f"https://github.com/{owner}/{repo}/archive/{commit_sha}.tar.gz"
    async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
        resp = await client.get(tarball_url)
        resp.raise_for_status()

    local_path.mkdir(parents=True, exist_ok=True)

    with tarfile.open(fileobj=BytesIO(resp.content), mode="r:gz") as tar:
        # GitHub tarballs have a root dir like {repo}-{sha}/
        members = tar.getmembers()
        if members:
            root_prefix = members[0].name.split("/")[0] + "/"
        else:
            root_prefix = ""

        for member in members:
            if member.name == root_prefix.rstrip("/"):
                continue
            # Flatten: strip the root prefix
            member.name = member.name[len(root_prefix):]
            if not member.name:
                continue
            tar.extract(member, local_path, filter="data")

    return str(local_path)


def compute_code_hash(dir_path: str, subpath: str | None = None) -> str:
    """SHA-256 of the (file_path, file_sha256) pairs under ``dir_path``.

    When ``subpath`` is provided, only files under ``dir_path/subpath`` are
    included — paths in the digest stay relative to ``dir_path`` so a whole-
    repo hash is the deterministic superset of any subpath hash computed
    from the same checkout.
    """
    root = Path(dir_path).resolve()  # resolve once so all relative_to() calls match
    if subpath:
        # Forbid escape (".." segments) and absolute paths so the importer
        # and client both anchor consistently within the checkout.
        sp = Path(subpath)
        if sp.is_absolute() or ".." in sp.parts:
            raise ValueError(f"Invalid subpath: {subpath!r}")
        scope = (root / sp).resolve()
        # str() comparison is fine since both are already resolved/absolute.
        if scope != root and not str(scope).startswith(str(root) + "/"):
            raise ValueError(f"Subpath escapes root: {subpath!r}")
        if not scope.exists():
            raise ValueError(f"Subpath does not exist in checkout: {subpath!r}")
    else:
        scope = root

    entries: list[str] = []
    for file_path in scope.rglob("*"):
        if not file_path.is_file():
            continue
        if any(part in SKIP_DIRS for part in file_path.parts):
            continue
        rel = file_path.relative_to(root).as_posix()
        file_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        entries.append(f"{rel}:{file_hash}\n")

    entries.sort()
    combined = "".join(entries)
    return hashlib.sha256(combined.encode()).hexdigest()


def verify_code_hash(dir_path: str, expected_hash: str, subpath: str | None = None) -> bool:
    return compute_code_hash(dir_path, subpath=subpath) == expected_hash


def read_service_agent_content(dir_path: str) -> str:
    root = Path(dir_path)

    # Priority 1: explicit instruction-file names. SKILL.md is the convention
    # the curator and most catalogue entries use; AGENT.md is the older
    # convention preserved for backward compatibility. README.md is the
    # last-resort fallback for repos that haven't adopted either.
    for name in ("SKILL.md", "AGENT.md", "README.md"):
        candidate = root / name
        if candidate.exists():
            return _truncate(candidate.read_text())

    # Priority 2: manifest.json with instructions_file pointer
    manifest = root / "manifest.json"
    if manifest.exists():
        data = json.loads(manifest.read_text())
        instructions_file = data.get("instructions_file")
        if instructions_file:
            instr_path = root / instructions_file
            if instr_path.exists():
                return _truncate(instr_path.read_text())

    # Fallback: list all files so the agent can pick one to read manually.
    files = sorted(
        str(f.relative_to(root).as_posix())
        for f in root.rglob("*")
        if f.is_file()
    )
    return (
        "No instruction file found. Files in this service agent:\n"
        + "\n".join(f"  - {f}" for f in files)
    )


def _truncate(content: str) -> str:
    if len(content) > MAX_CONTENT_CHARS:
        return (
            content[:MAX_CONTENT_CHARS]
            + "\n\n[Content truncated at 100,000 characters]"
        )
    return content
