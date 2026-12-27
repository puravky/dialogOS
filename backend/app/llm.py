from collections.abc import Awaitable, Callable
from math import ceil
from time import monotonic_ns

from langchain_core.language_models.chat_models import BaseChatModel
from openai import RateLimitError

from app.tracing import record


class ModelLimited(Exception):
    def __init__(self, seconds: int):
        self.seconds = seconds
        super().__init__("Model request limit reached")


class Quota:
    """One cooldown per model in the single API worker."""

    def __init__(self) -> None:
        self.until_ns = 0

    async def call[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        remaining = ceil((self.until_ns - monotonic_ns()) / 1_000_000_000)
        if remaining > 0:
            raise ModelLimited(remaining)
        try:
            return await operation()
        except RateLimitError as exc:
            retry = exc.response.headers.get("retry-after", "")
            seconds = int(retry) if retry.isdecimal() and len(retry) <= 5 else 60
            now = monotonic_ns()
            self.until_ns = max(self.until_ns, now + max(1, seconds) * 1_000_000_000)
            raise ModelLimited(ceil((self.until_ns - now) / 1_000_000_000)) from None


class Models:
    def __init__(
        self,
        primary: BaseChatModel,
        backup: BaseChatModel | None = None,
        quota: Quota | None = None,
        *,
        secondary: BaseChatModel | None = None,
    ):
        self.primary = primary
        self.backup = backup
        self.primary_quota = quota or Quota()
        self.backup_quota = Quota()
        self.secondary = secondary
        self.secondary_quota = Quota()

    async def call[T](
        self,
        operation: Callable[[BaseChatModel], Awaitable[T]],
        allow_backup: bool,
        started: Callable[[], bool] | None = None,
    ) -> T:
        candidates = [(self.primary, self.primary_quota, "")]
        if self.secondary is not None:
            candidates.append((self.secondary, self.secondary_quota, "groq_20b"))
        if allow_backup and self.backup is not None:
            candidates.append((self.backup, self.backup_quota, "openrouter"))

        waits = []
        for model, quota, fallback in candidates:
            if fallback:
                record(llm_fallback=fallback)
            try:
                return await quota.call(lambda model=model: operation(model))
            except ModelLimited as error:
                # Switching after a visible token would splice two answers together.
                if started and started():
                    raise
                waits.append(error.seconds)
        raise ModelLimited(min(waits))
