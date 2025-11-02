"""Celery dependencies and configuration."""

from functools import lru_cache

import redis
from celery import Celery

from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)


@lru_cache()
def get_celery_app() -> Celery:
    """Get cached Celery app instance."""
    from app.tasks.process_document import celery_app
    return celery_app


def check_redis_health() -> bool:
    """
    Check Redis connectivity for Celery broker.

    Returns:
        bool: True if Redis is accessible, False otherwise
    """
    try:
        # Parse Redis URL
        redis_url = str(settings.redis_url)
        redis_client = redis.from_url(redis_url)
        redis_client.ping()
        return True
    except Exception as e:
        logger.error("Redis health check failed", error=str(e))
        return False


def check_celery_health() -> bool:
    """
    Check Celery worker health.

    Returns:
        bool: True if Celery workers are available, False otherwise
    """
    try:
        celery_app = get_celery_app()
        inspect = celery_app.control.inspect()
        stats = inspect.stats()

        if stats:
            active_workers = len(stats)
            logger.info("Celery health check", active_workers=active_workers)
            return active_workers > 0
        else:
            logger.warning("No active Celery workers found")
            return False

    except Exception as e:
        logger.error("Celery health check failed", error=str(e))
        return False
