from collections.abc import Awaitable, Callable
from math import ceil
from time import monotonic

from langchain_core.language_models.chat_models import BaseChatModel
from openai import RateLimitError

from app.tracing import record


class ModelLimited(Exception):
    def __init__(self, seconds: int):
        self.seconds = seconds
        super().__init__("Model request limit reached")


class Quota:
    """One cooldown per provider in the single API worker."""

    def __init__(self) -> None:
        self.until = 0.0

    async def call[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        remaining = ceil(self.until - monotonic())
        if remaining > 0:
            raise ModelLimited(remaining)
        try:
            return await operation()
        except RateLimitError as exc:
            retry = exc.response.headers.get("retry-after", "")
            seconds = int(retry) if retry.isdecimal() and len(retry) <= 5 else 60
            now = monotonic()
            self.until = max(self.until, now + max(1, seconds))
            raise ModelLimited(ceil(self.until - now)) from None


class Models:
    def __init__(
        self,
        primary: BaseChatModel,
        backup: BaseChatModel | None = None,
        quota: Quota | None = None,
    ):
        self.primary = primary
        self.backup = backup
        self.primary_quota = quota or Quota()
        self.backup_quota = Quota()

    async def call[T](
        self,
        operation: Callable[[BaseChatModel], Awaitable[T]],
        allow_backup: bool,
        started: Callable[[], bool] | None = None,
    ) -> T:
        try:
            return await self.primary_quota.call(lambda: operation(self.primary))
        except ModelLimited as primary_error:
            backup = self.backup
            if not allow_backup or backup is None or (started and started()):
                raise
            record(llm_fallback="openrouter")
            try:
                return await self.backup_quota.call(lambda: operation(backup))
            except ModelLimited as backup_error:
                raise ModelLimited(
                    min(primary_error.seconds, backup_error.seconds)
                ) from None
