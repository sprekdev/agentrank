# agentrank · https://sprek.dev
from datetime import date, datetime, timezone


def is_nonce_expired(expires_at: str) -> bool:
    expiry = datetime.fromisoformat(expires_at)
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= expiry


class RateLimiter:
    def __init__(self):
        self._count: int = 0
        self._date: date = date.today()

    def check(self, limit: int) -> tuple[bool, int]:
        today = date.today()
        if today != self._date:
            self._count = 0
            self._date = today
        remaining = max(0, limit - self._count)
        return (self._count < limit, remaining)

    def increment(self):
        today = date.today()
        if today != self._date:
            self._count = 0
            self._date = today
        self._count += 1
