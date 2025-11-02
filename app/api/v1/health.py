"""Health check endpoints."""

import time
from datetime import datetime

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logger import get_logger
from app.dependencies.celery import check_redis_health, check_celery_health
from app.dependencies.db import check_database_health
from app.schemas.document import HealthCheckResponse
from app.services.accounting_client import AccountingClient

logger = get_logger(__name__)

router = APIRouter()

# Track application start time
app_start_time = time.time()


@router.get(
    "",
    response_model=HealthCheckResponse,
    summary="Health check",
    description="Check the health status of the application and its dependencies",
    responses={
        200: {"description": "Service is healthy"},
        503: {"description": "Service is unhealthy"},
    },
)
async def health_check() -> JSONResponse:
    """
    Comprehensive health check for the application.

    Checks:
    - Database connectivity
    - Redis connectivity  
    - Accounting API availability
    - Application uptime

    Returns:
        HealthCheckResponse: Health status with component details
    """
    logger.info("Starting health check")

    # Check all components
    database_healthy = await check_database_health()
    redis_healthy = check_redis_health()

    # Check accounting API
    accounting_healthy = False
    try:
        async with AccountingClient() as client:
            accounting_healthy = await client.check_health()
    except Exception as e:
        logger.warning("Accounting API health check failed", error=str(e))

    # Calculate uptime
    uptime_seconds = time.time() - app_start_time

    # Determine overall health
    overall_healthy = all([
        database_healthy,
        redis_healthy,
        accounting_healthy,
    ])

    response_data = HealthCheckResponse(
        status="healthy" if overall_healthy else "unhealthy",
        version=settings.app_version,
        timestamp=datetime.utcnow(),
        database=database_healthy,
        redis=redis_healthy,
        accounting_api=accounting_healthy,
        uptime_seconds=uptime_seconds,
    )

    status_code = status.HTTP_200_OK if overall_healthy else status.HTTP_503_SERVICE_UNAVAILABLE

    logger.info(
        "Health check completed",
        overall_healthy=overall_healthy,
        database_healthy=database_healthy,
        redis_healthy=redis_healthy,
        accounting_healthy=accounting_healthy,
        uptime_seconds=uptime_seconds,
    )

    return JSONResponse(
        content=response_data.model_dump(),
        status_code=status_code,
    )


@router.get(
    "/ready",
    summary="Readiness probe",
    description="Kubernetes readiness probe endpoint",
    responses={
        200: {"description": "Service is ready"},
        503: {"description": "Service is not ready"},
    },
)
async def readiness_check() -> JSONResponse:
    """
    Readiness probe for Kubernetes deployments.

    Checks if the service is ready to receive traffic.
    """
    database_healthy = await check_database_health()
    redis_healthy = check_redis_health()

    if database_healthy and redis_healthy:
        return JSONResponse(
            content={"status": "ready"},
            status_code=status.HTTP_200_OK,
        )
    else:
        return JSONResponse(
            content={
                "status": "not_ready",
                "database": database_healthy,
                "redis": redis_healthy,
            },
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@router.get(
    "/live",
    summary="Liveness probe",
    description="Kubernetes liveness probe endpoint",
    responses={
        200: {"description": "Service is alive"},
    },
)
async def liveness_check() -> JSONResponse:
    """
    Liveness probe for Kubernetes deployments.

    Simple check to verify the service is running.
    """
    return JSONResponse(
        content={
            "status": "alive",
            "timestamp": datetime.utcnow().isoformat(),
        },
        status_code=status.HTTP_200_OK,
    )
