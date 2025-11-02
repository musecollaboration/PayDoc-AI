"""Accounting API client with retry logic and circuit breaker."""

import asyncio
from typing import Any

import httpx
from pybreaker import CircuitBreaker

from app.core.config import settings
from app.core.logger import get_logger
from app.schemas.posting import AccountingPosting, AccountingResponse

logger = get_logger(__name__)


class AccountingClientError(Exception):
    """Accounting client error."""
    pass


class AccountingClient:
    """Client for accounting system integration."""

    def __init__(self) -> None:
        """Initialize accounting client."""
        self._client: httpx.AsyncClient | None = None
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=settings.circuit_breaker_failure_threshold,
            recovery_timeout=settings.circuit_breaker_recovery_timeout,
            expected_exception=AccountingClientError,
            name="accounting_api_breaker",
        )

    async def __aenter__(self) -> "AccountingClient":
        """Async context manager entry."""
        self._client = httpx.AsyncClient(
            base_url=settings.accounting_api_url,
            timeout=httpx.Timeout(timeout=settings.accounting_api_timeout),
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"PayDoc-AI/{settings.app_version}",
            },
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        """Get HTTP client instance."""
        if self._client is None:
            raise AccountingClientError("Client not initialized. Use async context manager.")
        return self._client

    async def create_posting(self, posting: AccountingPosting) -> AccountingResponse:
        """
        Create accounting posting with retry and circuit breaker.

        Args:
            posting: Accounting posting data

        Returns:
            AccountingResponse with success status and posting ID

        Raises:
            AccountingClientError: On API errors or circuit breaker open
        """
        try:
            return await self._circuit_breaker(self._create_posting_with_retry, posting)
        except Exception as e:
            logger.error(
                "Accounting posting failed",
                document_id=str(posting.document_id),
                error=str(e),
                circuit_breaker_state=self._circuit_breaker.current_state,
            )
            raise AccountingClientError(f"Failed to create posting: {e}") from e

    async def check_health(self) -> bool:
        """
        Check accounting API health.

        Returns:
            True if API is healthy, False otherwise
        """
        try:
            response = await self.client.get("/health", timeout=5.0)
            is_healthy = response.status_code == 200

            logger.info(
                "Accounting API health check",
                status_code=response.status_code,
                is_healthy=is_healthy,
            )

            return is_healthy
        except Exception as e:
            logger.warning("Accounting API health check failed", error=str(e))
            return False

    async def _create_posting_with_retry(self, posting: AccountingPosting) -> AccountingResponse:
        """Create posting with exponential backoff retry."""
        last_exception: Exception | None = None

        for attempt in range(settings.accounting_api_retries + 1):
            try:
                logger.info(
                    "Attempting accounting posting",
                    document_id=str(posting.document_id),
                    attempt=attempt + 1,
                    max_attempts=settings.accounting_api_retries + 1,
                )

                response = await self.client.post(
                    "/internal/accounting/postings",
                    json=posting.model_dump(mode="json"),
                )

                if response.status_code == 200:
                    response_data = response.json()
                    accounting_response = AccountingResponse(**response_data)

                    logger.info(
                        "Accounting posting successful",
                        document_id=str(posting.document_id),
                        posting_id=accounting_response.posting_id,
                        attempt=attempt + 1,
                    )

                    return accounting_response

                elif response.status_code in (400, 422):
                    # Client errors - don't retry
                    error_detail = response.text
                    logger.error(
                        "Accounting posting client error",
                        document_id=str(posting.document_id),
                        status_code=response.status_code,
                        error_detail=error_detail,
                    )
                    raise AccountingClientError(
                        f"Client error {response.status_code}: {error_detail}"
                    )

                else:
                    # Server errors - retry
                    error_msg = f"Server error {response.status_code}: {response.text}"
                    logger.warning(
                        "Accounting posting server error, will retry",
                        document_id=str(posting.document_id),
                        status_code=response.status_code,
                        attempt=attempt + 1,
                    )
                    last_exception = AccountingClientError(error_msg)

            except httpx.TimeoutException as e:
                error_msg = f"Timeout error: {e}"
                logger.warning(
                    "Accounting posting timeout, will retry",
                    document_id=str(posting.document_id),
                    attempt=attempt + 1,
                    error=error_msg,
                )
                last_exception = AccountingClientError(error_msg)

            except httpx.ConnectError as e:
                error_msg = f"Connection error: {e}"
                logger.warning(
                    "Accounting posting connection error, will retry",
                    document_id=str(posting.document_id),
                    attempt=attempt + 1,
                    error=error_msg,
                )
                last_exception = AccountingClientError(error_msg)

            except Exception as e:
                error_msg = f"Unexpected error: {e}"
                logger.error(
                    "Accounting posting unexpected error",
                    document_id=str(posting.document_id),
                    attempt=attempt + 1,
                    error=error_msg,
                )
                last_exception = AccountingClientError(error_msg)

            # Calculate exponential backoff delay
            if attempt < settings.accounting_api_retries:
                delay = min(2 ** attempt, 30)  # Max 30 seconds
                logger.info(
                    "Retrying accounting posting",
                    document_id=str(posting.document_id),
                    delay_seconds=delay,
                    next_attempt=attempt + 2,
                )
                await asyncio.sleep(delay)

        # All retries exhausted
        if last_exception:
            raise last_exception
        else:
            raise AccountingClientError("All retry attempts failed")
