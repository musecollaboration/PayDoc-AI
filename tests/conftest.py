"""Pytest configuration and fixtures."""

import asyncio
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

# Add project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
def mock_environment():
    """Mock environment variables for testing."""
    test_env = {
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test_payDoc",
        "REDIS_URL": "redis://localhost:6379/1",
        "CELERY_BROKER_URL": "redis://localhost:6379/1",
        "SECRET_KEY": "test-secret-key-for-testing-only",
        "ENVIRONMENT": "testing",
        "LOG_LEVEL": "DEBUG",
        "SLACK_WEBHOOK_URL": "https://hooks.slack.com/test/webhook",
        "ACCOUNTING_API_URL": "http://test-accounting.local",
        "ACCOUNTING_API_KEY": "test-api-key",
        "OCR_CACHE_TTL": "3600",
        "MAX_FILE_SIZE": "10485760",  # 10MB
        "ALLOWED_FILE_TYPES": "application/pdf,image/jpeg,image/png",
        "RATE_LIMIT_PER_MINUTE": "10",
        "PROMETHEUS_PORT": "9090"
    }

    # Set test environment variables
    for key, value in test_env.items():
        os.environ[key] = value

    yield

    # Cleanup
    for key in test_env.keys():
        os.environ.pop(key, None)


@pytest.fixture
def mock_db_session():
    """Mock database session for testing."""
    from unittest.mock import AsyncMock

    session = AsyncMock()
    session.add = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.refresh = AsyncMock()
    session.execute = AsyncMock()

    return session


@pytest.fixture
def mock_redis():
    """Mock Redis client for testing."""
    from unittest.mock import AsyncMock

    redis_client = AsyncMock()
    redis_client.get = AsyncMock(return_value=None)
    redis_client.set = AsyncMock(return_value=True)
    redis_client.delete = AsyncMock(return_value=1)
    redis_client.exists = AsyncMock(return_value=False)

    return redis_client


@pytest.fixture
def mock_celery_task():
    """Mock Celery task for testing."""
    from unittest.mock import Mock

    task = Mock()
    task.id = "test-task-id"
    task.state = "PENDING"
    task.result = None
    task.delay = Mock(return_value=task)

    return task


@pytest.fixture
def sample_extracted_data():
    """Sample extracted data for testing."""
    from decimal import Decimal
    from app.schemas.document import ExtractedData

    return ExtractedData(
        inn="7707083893",
        kpp="123456789",
        bik="044525225",
        account_number="40702810400000000000",
        amount=Decimal("10000.00"),
        company_name="TEST COMPANY LLC",
        bank_name="SBERBANK",
        payment_purpose="Payment for services",
        document_date=None,
        document_number="DOC001"
    )


@pytest.fixture
def sample_validation_result():
    """Sample validation result for testing."""
    from app.schemas.document import ValidationResult

    return ValidationResult(
        is_valid=True,
        errors=[],
        confidence_score=0.95
    )


# Configure pytest-asyncio
pytest_asyncio.fixture(scope="session")


def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# Markers for test categories
def pytest_configure(config):
    """Configure pytest markers."""
    config.addinivalue_line(
        "markers", "unit: mark test as a unit test"
    )
    config.addinivalue_line(
        "markers", "integration: mark test as an integration test"
    )
    config.addinivalue_line(
        "markers", "slow: mark test as slow running"
    )
    config.addinivalue_line(
        "markers", "ocr: mark test as OCR-related"
    )
    config.addinivalue_line(
        "markers", "api: mark test as API-related"
    )
    config.addinivalue_line(
        "markers", "database: mark test as database-related"
    )


def pytest_collection_modifyitems(config, items):
    """Auto-assign markers based on test location."""
    for item in items:
        # Auto-mark unit tests
        if "tests/unit/" in str(item.fspath):
            item.add_marker(pytest.mark.unit)

        # Auto-mark integration tests
        if "tests/integration/" in str(item.fspath):
            item.add_marker(pytest.mark.integration)

        # Auto-mark slow tests
        if "slow" in item.name or "integration" in str(item.fspath):
            item.add_marker(pytest.mark.slow)

        # Auto-mark OCR tests
        if "ocr" in item.name or "test_ocr" in str(item.fspath):
            item.add_marker(pytest.mark.ocr)

        # Auto-mark API tests
        if "api" in item.name or "test_api" in str(item.fspath):
            item.add_marker(pytest.mark.api)


# Test database setup (if needed for integration tests)
@pytest.fixture(scope="session")
async def test_database():
    """Setup test database for integration tests."""
    # This would create a test database in real scenarios
    # For now, we'll just use mocks
    yield "test_database"


@pytest.fixture
def temp_file():
    """Create temporary file for testing."""
    import tempfile

    with tempfile.NamedTemporaryFile(delete=False) as f:
        temp_path = Path(f.name)

    yield temp_path

    # Cleanup
    if temp_path.exists():
        temp_path.unlink()


class AsyncMockContextManager:
    """Async context manager for mocking."""

    def __init__(self, mock_obj):
        self.mock_obj = mock_obj

    async def __aenter__(self):
        return self.mock_obj

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Exit async context manager."""
        if exc_type is not None:
            # Log any exceptions for debugging
            import logging
            logger = logging.getLogger(__name__)
            logger.debug(f"Exception in async context: {exc_type.__name__}: {exc_val}")
        return False


@pytest.fixture
def async_mock_context():
    """Factory for creating async mock context managers."""
    def _create_async_mock(mock_obj):
        return AsyncMockContextManager(mock_obj)
    return _create_async_mock
