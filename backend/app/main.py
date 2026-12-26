from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langchain_openai import ChatOpenAI
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from app.api.documents import router as documents_router
from app.api.threads import router as threads_router
from app.auth import SupabaseTokenVerifier
from app.briefs import build_review_graph
from app.briefs import router as briefs_router
from app.config import Settings, get_settings
from app.database import DatabasePool, TimedSaver, configure_connection
from app.graph import build_chat_graph
from app.limits import RequestLimits, limit_writes
from app.llm import Quota
from app.repositories import ChatSessionRepository
from app.schemas import HealthResponse, ReadinessResponse
from app.services import ChatService
from app.tracing import TraceRequests, make_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings: Settings = app.state.settings
    app.state.ready = False
    app.state.chat_service = None
    app.state.token_verifier = None

    if not settings.runtime_is_configured:
        if settings.environment == "production":
            raise RuntimeError("Production runtime configuration is incomplete")
        yield
        return

    database_url = settings.database_url
    supabase_url = settings.supabase_url
    groq_api_key = settings.groq_api_key
    assert database_url is not None
    assert supabase_url is not None
    assert groq_api_key is not None

    pool = DatabasePool(
        conninfo=database_url.get_secret_value(),
        min_size=settings.database_pool_min_size,
        max_size=settings.database_pool_max_size,
        open=False,
        configure=configure_connection,
        # Idle connections can go stale when a laptop changes networks.
        check=AsyncConnectionPool[AsyncConnection[DictRow]].check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await pool.open()
    await pool.wait()
    app.state.pool = pool

    checkpointer = TimedSaver(pool)
    app.state.review = build_review_graph(checkpointer)
    chat_model = ChatOpenAI(
        model=settings.llm_model,
        api_key=groq_api_key,
        base_url=str(settings.llm_base_url),
        temperature=0,
        max_retries=0,
        max_tokens=settings.output_tokens,
    )
    secondary = None
    if (
        settings.llm_model == "openai/gpt-oss-120b"
        and str(settings.llm_base_url).rstrip("/") == "https://api.groq.com/openai/v1"
    ):
        secondary = ChatOpenAI(
            model="openai/gpt-oss-20b",
            api_key=groq_api_key,
            base_url=str(settings.llm_base_url),
            temperature=0,
            max_retries=0,
            max_tokens=settings.output_tokens,
        )
    title_model = ChatOpenAI(
        model=settings.llm_model,
        api_key=groq_api_key,
        base_url=str(settings.llm_base_url),
        temperature=0,
        max_retries=0,
        # Reasoning models count reasoning and visible title tokens together.
        max_tokens=512,
    )

    backup = None
    if settings.openrouter_api_key:
        backup = ChatOpenAI(
            model="nvidia/nemotron-3.5-super-vl:free",
            base_url="https://openrouter.ai/api/v1",
            api_key=settings.openrouter_api_key,
            extra_body={"reasoning": {"enabled": False}},
            max_retries=0,
            max_tokens=settings.output_tokens,
        )
    quota = Quota()
    app.state.token_verifier = SupabaseTokenVerifier(str(supabase_url))
    app.state.chat_service = ChatService(
        repository=ChatSessionRepository(pool),
        graph=build_chat_graph(
            chat_model,
            checkpointer,
            pool,
            settings.input_tokens,
            backup=backup,
            secondary=secondary,
            quota=quota,
        ),
        title_model=title_model,
        quota=quota,
    )
    app.state.trace_client = make_client(settings)
    app.state.ready = True

    try:
        yield
    finally:
        app.state.ready = False
        await pool.close()
        if app.state.trace_client:
            app.state.trace_client.close(timeout=3)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    application = FastAPI(
        title=resolved_settings.app_name,
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.limits = RequestLimits(resolved_settings)
    application.state.ready = False
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[str(resolved_settings.frontend_origin).rstrip("/")],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Retry-After"],
    )
    application.add_middleware(TraceRequests)
    for router in (threads_router, briefs_router, documents_router):
        application.include_router(router, dependencies=[Depends(limit_writes)])

    @application.get("/health", response_model=HealthResponse, tags=["operations"])
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=resolved_settings.app_name,
            environment=resolved_settings.environment,
        )

    @application.get("/ready", response_model=ReadinessResponse, tags=["operations"])
    async def readiness() -> ReadinessResponse:
        return ReadinessResponse(ready=application.state.ready)

    return application


app = create_app()
