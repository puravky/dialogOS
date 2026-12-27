from collections import Counter, deque
from collections.abc import AsyncIterator
from math import ceil
from time import monotonic
from uuid import UUID

from fastapi import HTTPException, Request

from app.auth import CurrentUser
from app.config import Settings


class RequestLimits:
    """Single event loop. Admission and release have no await points."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.recent: deque[tuple[float, UUID]] = deque()
        self.active: Counter[UUID] = Counter()
        self.writers: set[tuple[UUID, UUID]] = set()

    def enter(self, user: UUID, thread: UUID | None) -> None:
        now = monotonic()
        while self.recent and self.recent[0][0] <= now - 60:
            self.recent.popleft()
        if thread and (user, thread) in self.writers:
            raise HTTPException(409, "This session is busy. Wait for it to finish.")
        if self.active[user] >= self.settings.active_per_user:
            raise HTTPException(
                429,
                "Wait for an active request to finish.",
                headers={"Retry-After": "2"},
            )
        times = [t for t, uid in self.recent if uid == user]
        if len(times) >= self.settings.requests_per_minute:
            retry = times[0]
        elif len(self.recent) >= self.settings.global_requests_per_minute:
            retry = self.recent[0][0]
        else:
            self.recent.append((now, user))
            self.active[user] += 1
            if thread:
                self.writers.add((user, thread))
            return
        wait = max(1, ceil(retry + 60 - now))
        raise HTTPException(
            429,
            f"Request limit reached. Try again in {wait}s.",
            headers={"Retry-After": str(wait)},
        )

    def leave(self, user: UUID, thread: UUID | None) -> None:
        if thread:
            self.writers.discard((user, thread))
        self.active[user] -= 1
        if not self.active[user]:
            del self.active[user]


async def limit_writes(request: Request, user: CurrentUser) -> AsyncIterator[None]:
    if request.method not in {"POST", "PATCH", "DELETE"}:
        yield
        return
    limits: RequestLimits = request.app.state.limits
    value = request.path_params.get("thread_id")
    try:
        thread = UUID(value) if value else None
    except ValueError as exc:
        raise HTTPException(422, "Invalid session ID.") from exc
    limits.enter(user.id, thread)
    try:
        yield
    finally:
        limits.leave(user.id, thread)
