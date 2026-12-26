import asyncio
import logging
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from langsmith import Client, agent_address, tracing_context
from langsmith.run_trees import RunTree
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings

logger = logging.getLogger(__name__)
_root = ContextVar[RunTree | None]("trace_root", default=None)
_parent = ContextVar[RunTree | None]("trace_parent", default=None)


def record(**metrics: int | bool | str) -> None:
    if root := _root.get():
        root.add_outputs(metrics)


def failed(reason: str) -> None:
    if root := _root.get():
        root.error = reason


def make_client(settings: Settings) -> Client | None:
    if not settings.langsmith_tracing:
        return None
    if not settings.langsmith_api_key or not settings.langsmith_agent_id:
        logger.warning("Tracing disabled. Set the LangSmith API key and agent ID.")
        return None
    prefix = "eu." if settings.langsmith_region == "eu" else ""
    try:
        return Client(
            api_url=settings.langsmith_endpoint
            or f"https://{prefix}api.smith.langchain.com",
            api_key=settings.langsmith_api_key.get_secret_value(),
            omit_traced_runtime_info=True,
            hide_inputs=True,
        )
    except Exception:
        logger.warning("LangSmith client unavailable. Tracing disabled.")
        return None


@contextmanager
def span(name: str) -> Generator[dict[str, int | bool | str]]:
    """Only pass fixed labels and counts. Never serialize graph state or exceptions."""
    root = _root.get()
    metrics: dict[str, int | bool | str] = {}
    if root is None:
        yield metrics
        return
    try:
        child = (_parent.get() or root).create_child(name)
    except Exception:
        yield metrics
        return
    token = _parent.set(child)
    try:
        yield metrics
    except BaseException as exc:
        child.end(error=type(exc).__name__)
        raise
    else:
        child.end(outputs=metrics)
    finally:
        _parent.reset(token)


class TraceRequests:
    """Keep the trace alive until the SSE response finishes or disconnects."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope["app"].state
        client = getattr(state, "trace_client", None)
        path = scope["path"]
        name = None
        if scope["method"] == "POST":
            if path.endswith("/messages"):
                name = "chat"
            elif path.endswith("/brief"):
                name = "brief.draft"
            elif path.endswith("/brief/decision"):
                name = "brief.review"
            elif path.startswith("/api/documents/") and not path.endswith("/extract"):
                name = "pdf.upload"
        # Automatic LangChain tracing would also capture messages and identifiers.
        with tracing_context(enabled=False):
            if client is None or name is None:
                await self.app(scope, receive, send)
                return
            settings = state.settings
            try:
                address = agent_address(
                    settings.langsmith_agent_id,
                    settings.langsmith_agent_environment
                    or (
                        "production"
                        if settings.environment == "production"
                        else "local"
                    ),
                )
                root = RunTree(name=name, address=address, ls_client=client)
            except Exception:
                logger.warning("Cannot start LangSmith trace. Check the agent ID.")
                await self.app(scope, receive, send)
                return
            token = _root.set(root)

            async def track_status(message: Message) -> None:
                if message["type"] == "http.response.start":
                    record(http_status=message["status"])
                    if message["status"] >= 400:
                        failed(f"HTTP {message['status']}")
                await send(message)

            try:
                await self.app(scope, receive, track_status)
            except BaseException as exc:
                root.error = type(exc).__name__
                raise
            finally:
                _root.reset(token)
                try:
                    root.end()
                    await asyncio.to_thread(root.post, exclude_child_runs=False)
                except Exception:
                    logger.warning("Failed to submit LangSmith trace.")
