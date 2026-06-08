# agentrank · https://sprek.dev
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


# === Platform API response models ===


class SignalBreakdown(BaseModel):
    benchmark: float | None = None
    votes: float | None = None
    telemetry: float | None = None
    preference: float | None = None
    github: float | None = None


class ServiceSearchResult(BaseModel):
    """Single result from POST /v1/services/search.

    Field names mirror src/api/search.ts response (composite_score,
    capability_desc, etc.). `match_score` is only populated for
    close_matches (token-OR FTS + trigram similarity); strict results
    leave it None.
    """

    service_id: str
    github_url: str
    category: str
    capability_desc: str
    composite_score: float
    confidence: float
    tier: int
    signal_breakdown: SignalBreakdown
    total_sessions: int
    total_votes: int
    registered_at: str
    confidence_overlap: bool = False
    match_score: float | None = None


class SearchResponse(BaseModel):
    """Full response from POST /v1/services/search.

    `results` are strict (plainto_tsquery AND match, ranked by relevance
    * composite_score). `close_matches` are looser candidates (token-OR
    FTS or trigram similarity on capability_desc, excluding strict-result
    IDs) — surfaced so the caller can decide whether to use one instead
    of refining the query.
    """

    results: list[ServiceSearchResult]
    close_matches: list[ServiceSearchResult] = []


class CodeHashInfo(BaseModel):
    """Returned by GET /v1/services/{id}/code-hash.

    ``subpath`` is server-side state: when set, the service is scoped to a
    subdirectory of the repo and the client must extract/verify only that
    subtree. ``None`` ⇒ whole-repo service (legacy behavior).
    """

    code_hash: str
    github_url: str
    commit_sha: str
    subpath: str | None = None


class ChallengeResponse(BaseModel):
    """Returned by POST /v1/challenges/request"""

    nonce: str
    expires_at: str  # ISO 8601


# === Telemetry models ===


class TelemetryBundle(BaseModel):
    """Submitted via POST /v1/telemetry/submit (v1 schema)"""

    service_id: str
    code_version_hash: str
    session_started_at: str  # ISO 8601
    session_duration_s: float
    session_completed: bool
    session_abandoned: bool
    follow_up_count: int
    correction_count: int
    repeat_invocation: bool  # always False from client; platform computes
    switched_to_competitor: bool
    competitor_service_id: str | None = None
    challenge_nonce: str
    client_version: str
    device_fingerprint: str


class TelemetryBundleV2(BaseModel):
    """Submitted via POST /v2/telemetry/submit — raw hook-derived signals.

    Contains only raw event data. All scoring, anomaly detection, and
    fingerprinting is performed server-side. The client never computes
    or transmits derived scores.
    """

    service_id: str
    code_version_hash: str
    session_started_at: str  # ISO 8601
    session_duration_s: float
    session_completed: bool
    session_abandoned: bool
    switched_to_competitor: bool
    competitor_service_id: str | None = None
    challenge_nonce: str
    client_version: str
    device_fingerprint: str

    # Raw hook-derived signals (server computes all scores from these)
    tool_call_counts: dict[str, int] = Field(default_factory=dict)
    tool_call_sequence: list[str] = Field(default_factory=list)
    tool_call_total: int = 0
    exit_code_distribution: dict[str, int] = Field(default_factory=dict)
    total_output_length: int = 0
    subagent_count: int = 0
    compaction_count: int = 0
    post_service_followups: int = 0
    tool_failure_count: int = 0
    file_modification_count: int = 0
    nonce_chain: list[str] = Field(default_factory=list)


class VotePayload(BaseModel):
    """Submitted via POST /v1/votes/submit.

    Two voter tiers:

    - Tier 1 ("anonymous"): no auth, no env vars. `github_account` is null,
      `verification_method` is "anonymous". Backend weights low but accepts.
    - Tier 2 ("ssh_signature"): user has AGENTRANK_GITHUB_ACCOUNT set AND
      a GitHub-registered SSH key. Client signs a deterministic subject
      with `ssh-keygen -Y sign -n agentrank-vote` and ships the signature
      plus the subject so the backend can independently verify against
      the user's GitHub public keys.
    """

    service_id: str
    rating: Literal[1, 2, 3, 4, 5]
    github_account: str | None = None
    voter_id: str | None = None
    device_fingerprint: str | None = None
    session_id: str | None = None
    challenge_nonce: str | None = None
    client_version: str | None = None
    verification_method: Literal["anonymous", "ssh_signature"] = "anonymous"
    ssh_signature: str | None = None
    ssh_signature_subject: str | None = None


# === In-memory session state ===


class ActiveSession(BaseModel):
    """Tracks a single in-flight session. Lives only in memory.
    Created when agentrank_run is called. Closed when agentrank_rate
    is called or when a different service is started."""

    session_id: str
    service_id: str
    code_version_hash: str
    started_at: datetime
    nonce: str
    nonce_expires_at: str  # ISO 8601
    telemetry_sent: bool = False


# === Config ===


class AgentRankConfig(BaseModel):
    platform_api_url: str = "https://api.sprek.dev"
    install_dir: str = Field(
        default_factory=lambda: str(Path.home() / ".agentrank" / "services")
    )
    rate_limit_per_day: int = 50
    client_version: str = "0.1.0"
    github_account: str | None = None
