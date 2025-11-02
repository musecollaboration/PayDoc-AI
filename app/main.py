"""Main FastAPI application with production-ready setup."""

import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.v1 import upload, health
from app.core.config import settings
from app.core.logger import configure_logging, get_logger
from app.dependencies.db import check_database_health
from app.dependencies.celery import check_redis_health

# Configure logging first
configure_logging()
logger = get_logger(__name__)

# Prometheus metrics
REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "endpoint", "status_code"]
)

REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "endpoint"]
)

DOCUMENT_PROCESSING_COUNT = Counter(
    "documents_processed_total",
    "Total documents processed",
    ["status"]
)

DOCUMENT_PROCESSING_DURATION = Histogram(
    "document_processing_seconds",
    "Document processing duration in seconds"
)

FALLBACK_COUNT = Counter(
    "fallback_triggered_total",
    "Total fallback to manual review triggered"
)

ACCOUNTING_API_CALLS = Counter(
    "accounting_api_calls_total",
    "Total accounting API calls",
    ["status"]
)

# Rate limiter
limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan management.

    Handles startup and shutdown events for the FastAPI application.
    """
    # Startup
    logger.info(
        "Starting PayDoc AI application",
        version=settings.app_version,
        environment=settings.environment,
        debug=settings.debug,
    )

    # Check dependencies on startup
    db_healthy = await check_database_health()
    redis_healthy = check_redis_health()

    if not db_healthy:
        logger.error("Database connection failed on startup")
        raise RuntimeError("Database connection failed")

    if not redis_healthy:
        logger.error("Redis connection failed on startup")
        raise RuntimeError("Redis connection failed")

    logger.info(
        "Application startup completed",
        database_healthy=db_healthy,
        redis_healthy=redis_healthy,
    )

    yield

    # Shutdown
    logger.info("Shutting down PayDoc AI application")


def create_app() -> FastAPI:
    """
    Create and configure FastAPI application.

    Returns:
        FastAPI: Configured application instance
    """
    app = FastAPI(
        title="PayDoc AI",
        description="Production-ready service for automatic payment document processing",
        version=settings.app_version,
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
        openapi_url="/openapi.json" if settings.debug else None,
        lifespan=lifespan,
    )

    # Add rate limiting
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Security middleware
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_hosts + ["*"] if settings.debug else settings.allowed_hosts,
    )

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    # Compression middleware
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # Custom middleware for metrics and logging
    app.add_middleware(PrometheusMiddleware)
    app.add_middleware(LoggingMiddleware)

    # Include routers
    app.include_router(
        health.router,
        prefix="/health",
        tags=["Health"],
    )

    app.include_router(
        upload.router,
        prefix=settings.api_v1_prefix,
        tags=["Documents"],
    )

    # Prometheus metrics endpoint
    if settings.prometheus_enabled:
        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            """Prometheus metrics endpoint."""
            return Response(
                generate_latest(),
                media_type=CONTENT_TYPE_LATEST,
            )

    return app


class PrometheusMiddleware:
    """Middleware for Prometheus metrics collection."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        start_time = time.time()

        # Create a wrapper to capture response
        response_sent = False
        status_code = 500  # Default to 500 if something goes wrong

        async def send_wrapper(message):
            nonlocal response_sent, status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_sent = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # Record metrics
            duration = time.time() - start_time
            method = request.method
            endpoint = self._get_endpoint_name(request)

            REQUEST_COUNT.labels(
                method=method,
                endpoint=endpoint,
                status_code=status_code,
            ).inc()

            REQUEST_DURATION.labels(
                method=method,
                endpoint=endpoint,
            ).observe(duration)

    def _get_endpoint_name(self, request: Request) -> str:
        """Get normalized endpoint name for metrics."""
        path = request.url.path

        # Normalize paths with IDs
        if "/documents/" in path and len(path.split("/")) > 3:
            return "/v1/documents/{id}"

        return path


class LoggingMiddleware:
    """Middleware for structured request/response logging."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        start_time = time.time()

        # Log request
        logger.info(
            "HTTP request started",
            method=request.method,
            path=request.url.path,
            query_params=str(request.query_params),
            client_ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )

        # Capture response details
        status_code = 500

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as e:
            duration = time.time() - start_time
            logger.error(
                "HTTP request failed",
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                duration_seconds=duration,
                error=str(e),
            )
            raise
        else:
            duration = time.time() - start_time

            log_level = "info"
            if status_code >= 500:
                log_level = "error"
            elif status_code >= 400:
                log_level = "warning"

            getattr(logger, log_level)(
                "HTTP request completed",
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                duration_seconds=duration,
            )


# Create application instance
app = create_app()
