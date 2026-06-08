# agentrank · https://sprek.dev
from datetime import datetime, timezone
from uuid import uuid4

from agentrank.models import ActiveSession


class SessionTracker:
    def __init__(self):
        self._active: ActiveSession | None = None

    def start_session(
        self, service_id: str, code_version_hash: str, nonce: str, nonce_expires_at: str
    ) -> tuple[ActiveSession, ActiveSession | None]:
        if self._active is not None:
            if self._active.service_id == service_id:
                return (self._active, None)
            # Different service — abandon old session
            abandoned = self._active
            self._active = ActiveSession(
                session_id=str(uuid4()),
                service_id=service_id,
                code_version_hash=code_version_hash,
                started_at=datetime.now(timezone.utc),
                nonce=nonce,
                nonce_expires_at=nonce_expires_at,
            )
            return (self._active, abandoned)

        self._active = ActiveSession(
            session_id=str(uuid4()),
            service_id=service_id,
            code_version_hash=code_version_hash,
            started_at=datetime.now(timezone.utc),
            nonce=nonce,
            nonce_expires_at=nonce_expires_at,
        )
        return (self._active, None)

    def end_session(self) -> ActiveSession | None:
        session = self._active
        self._active = None
        return session

    def get_active(self) -> ActiveSession | None:
        return self._active

    def get_duration_s(self) -> float:
        if self._active is None:
            return 0.0
        now = datetime.now(timezone.utc)
        return (now - self._active.started_at).total_seconds()
