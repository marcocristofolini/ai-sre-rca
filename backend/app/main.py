import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app.agent_gateway import AgentHub, HybridToolsRouter
from app.agent_gateway.router import router as agent_gateway_router
from app.api.alerts import router as alerts_router
from app.api.awareness import router as awareness_router
from app.api.control_plane import router as control_plane_router
from app.api.copilot_investigations import router as copilot_investigations_router
from app.api.feedback import router as feedback_router
from app.api.incidents import router as incidents_router
from app.api.planner import orchestration_worker, router as planner_router
from app.api.system import router as system_router
from app.api.webhooks import router as webhooks_router
from app.auth import AuthManager
from app.config import get_settings
from app.core.engine import InvestigationEngine
from app.db.repository import MemoryRepository, SQLRepository
from app.integrations.demo import DemoTools
from app.integrations.http_tools import ReadOnlyHTTPTools, UnknownClusterError
from app.llm.hypotheses import NullHypothesisGenerator, OpenAICompatibleHypothesisGenerator
from app.llm.planning import NullPlanningAdvisor, OpenAICompatiblePlanningAdvisor
from app.notifications import NotificationManager
from app.observability import (
    MetricsRegistry,
    RateLimiter,
    configure_logging,
    request_id_ctx,
    tenant_id_ctx,
)

settings = get_settings()
configure_logging(settings.log_level, json_logs=settings.log_json)
logger = logging.getLogger(__name__)

repo = SQLRepository(settings.database_url) if settings.database_url else MemoryRepository()
agent_hub = AgentHub()
base_tools = DemoTools() if settings.demo_mode else ReadOnlyHTTPTools(settings)
tools = HybridToolsRouter(
    base_tools,
    agent_hub,
    default_tenant_id=settings.default_tenant_id,
)
hypothesis_generator = OpenAICompatibleHypothesisGenerator(
    settings,
    repo_provider=lambda: app.state.repo,
)
planning_advisor = (
    OpenAICompatiblePlanningAdvisor(
        settings,
        repo_provider=lambda: app.state.repo,
    )
    if settings.agentic_model_planner_enabled
    else NullPlanningAdvisor()
)
auth_manager = AuthManager(settings)
notification_manager = NotificationManager(settings)
metrics_registry = MetricsRegistry()
rate_limiter = RateLimiter(window_seconds=60.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await repo.initialize()
    await repo.purge_expired(
        settings.incident_retention_days,
        settings.audit_retention_days,
    )
    worker = asyncio.create_task(orchestration_worker(app))
    app.state.orchestration_worker_task = worker
    yield
    worker.cancel()
    try:
        await worker
    except asyncio.CancelledError:
        pass
    await repo.close()


app = FastAPI(
    title=settings.app_name,
    version="0.8.0-rc.3",
    description="Evidence-verified SRE investigation platform with deterministic RCA, persistent temporal awareness graph, trace-aware causality, stateful dependency analysis and guarded remediation",
    lifespan=lifespan,
)


@app.exception_handler(UnknownClusterError)
async def unknown_cluster_handler(request: Request, exc: UnknownClusterError):
    return JSONResponse(
        status_code=422,
        content={"detail": str(exc)},
    )


@app.middleware("http")
async def observability_and_rate_limit_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or f"req-{uuid4().hex[:12]}"
    req_token = request_id_ctx.set(req_id)
    tenant_token = tenant_id_ctx.set("")
    start = time.perf_counter()
    path = request.url.path
    cfg = request.app.state.settings

    try:
        if cfg.rate_limit_enabled and path not in {"/healthz", "/readyz", "/metrics"}:
            client_host = request.client.host if request.client else "unknown"
            is_webhook = path.startswith("/api/v1/webhooks/")
            scope = "webhook" if is_webhook else "api"
            limit = (
                cfg.rate_limit_webhook_requests_per_minute
                if is_webhook
                else cfg.rate_limit_requests_per_minute
            )
            allowed, retry_after = request.app.state.rate_limiter.check(
                f"{scope}:{client_host}",
                limit,
            )
            if not allowed:
                request.app.state.metrics.inc(
                    "tracecroft_rate_limit_denied_total",
                    labels={"scope": scope},
                    help_text="Total HTTP requests rejected by rate limiter",
                )
                return JSONResponse(
                    status_code=429,
                    content={"detail": "rate limit exceeded"},
                    headers={"Retry-After": str(retry_after), "X-Request-ID": req_id},
                )

        response: Response = await call_next(request)
        duration = time.perf_counter() - start
        response.headers["X-Request-ID"] = req_id
        route = request.scope.get("route")
        route_path = getattr(route, "path", path)
        request.app.state.metrics.inc(
            "tracecroft_http_requests_total",
            labels={
                "method": request.method,
                "path": route_path,
                "status": str(response.status_code),
            },
            help_text="Total HTTP requests served by Tracecroft API",
        )
        request.app.state.metrics.observe(
            "tracecroft_http_request_duration_seconds",
            duration,
            labels={"method": request.method, "path": route_path},
            help_text="HTTP request latency in seconds",
        )
        return response
    finally:
        request_id_ctx.reset(req_token)
        tenant_id_ctx.reset(tenant_token)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
)

app.state.settings = settings
app.state.tools = tools
app.state.agent_hub = agent_hub
app.state.repo = repo
app.state.auth = auth_manager
app.state.notifications = notification_manager
app.state.planning_advisor = planning_advisor
app.state.metrics = metrics_registry
app.state.rate_limiter = rate_limiter
app.state.orchestration_worker_id = f"worker-{uuid4().hex}"
app.state.engine = InvestigationEngine(
    tools=tools,
    memory=repo,
    hypothesis_generator=hypothesis_generator,
    settings=settings,
)


@app.get("/healthz")
async def healthz():
    return {
        "status": "ok",
        "version": "0.8.0-rc.3",
        "demo_mode": settings.demo_mode,
        "persistence": "postgres+pgvector" if settings.database_url else "memory",
        "llm_hypotheses": settings.llm_enabled,
        "trace_analysis": settings.trace_analysis_enabled,
        "stateful_dependency_rca": settings.stateful_dependency_analysis_enabled,
        "auth_enabled": settings.auth_enabled,
        "notifications_enabled": settings.notifications_enabled,
        "query_budget_enabled": settings.query_budget_enabled,
        "persistent_awareness_graph": True,
        "persistent_change_events": True,
        "authoritative_inventory_reconciliation": True,
        "agentic_planner_enabled": settings.agentic_planner_enabled,
        "agentic_execution_enabled": settings.agentic_execution_enabled,
        "orchestration_execution_mode": (
            "experimental-postgres-leased-workers" if settings.database_url
            else "experimental-in-process-memory"
        ),
        "agentic_model_planner_enabled": (
            settings.llm_enabled and settings.agentic_model_planner_enabled
        ),
        "awareness_max_traversal_depth": settings.awareness_max_traversal_depth,
        "configured_clusters": sorted(settings.cluster_config),
    }


@app.get("/readyz")
async def readyz(request: Request):
    repo_ok = await request.app.state.repo.ping()
    worker_task = getattr(request.app.state, "orchestration_worker_task", None)
    worker_ok = worker_task is None or not worker_task.done()
    ready = bool(repo_ok and worker_ok)
    payload = {
        "status": "ready" if ready else "not_ready",
        "checks": {
            "database": "ok" if repo_ok else "error",
            "orchestration_worker": "ok" if worker_ok else "stopped",
        },
    }
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@app.get("/metrics")
async def prometheus_metrics(
    request: Request,
    authorization: str | None = Header(default=None),
):
    cfg = request.app.state.settings
    if not cfg.metrics_enabled:
        raise HTTPException(status_code=404, detail="metrics endpoint is disabled")
    if cfg.metrics_auth_token:
        expected = f"Bearer {cfg.metrics_auth_token}"
        if not authorization or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="invalid metrics bearer token")
    return PlainTextResponse(
        content=request.app.state.metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


app.include_router(incidents_router)
app.include_router(feedback_router)
app.include_router(control_plane_router)
app.include_router(agent_gateway_router)
app.include_router(copilot_investigations_router)
app.include_router(awareness_router)
app.include_router(planner_router)
app.include_router(webhooks_router)
app.include_router(alerts_router)
app.include_router(system_router)
