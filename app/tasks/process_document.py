"""Celery tasks for document processing."""

import time
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from celery import Celery
from celery.exceptions import Retry
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.fallback import FallbackProcessor
from app.core.ocr import get_ocr_service
from app.core.validator import ValidationService
from app.dependencies.db import get_async_session_context
from app.models.document import Document
from app.schemas.document import DocumentUpdate, ExtractedData
from app.schemas.posting import AccountingPosting
from app.services.accounting_client import AccountingClient
from app.services.notification import NotificationService

# Configure structured logging for Celery
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(20),  # INFO level
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger(__name__)

# Create Celery app
celery_app = Celery(
    "paydoc_ai",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.tasks.process_document"],
)

# Configure Celery
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes
    task_soft_time_limit=25 * 60,  # 25 minutes
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    worker_disable_rate_limits=False,
    task_routes={
        "app.tasks.process_document.process_document": {"queue": "document_processing"},
        "app.tasks.process_document.process_manual_review": {"queue": "manual_review"},
    },
    task_annotations={
        "*": {"rate_limit": "10/s"},
        "app.tasks.process_document.process_document": {
            "rate_limit": "5/s",
            "priority": 5,
        },
        "app.tasks.process_document.process_manual_review": {
            "rate_limit": "2/s",
            "priority": 8,
        },
    },
)


class DocumentProcessingError(Exception):
    """Document processing error."""

    def __init__(self, message: str, document_id: str | None = None, details: dict[str, Any] | None = None):
        """Initialize document processing error with message and optional details."""
        super().__init__(message)
        self.message = message
        self.document_id = document_id
        self.details = details or {}


@celery_app.task(
    bind=True,
    autoretry_for=(DocumentProcessingError, ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=300,  # 5 minutes max
    retry_jitter=True,
    max_retries=3,
    default_retry_delay=60,  # 1 minute
)
def process_document(self, document_id: str) -> dict[str, Any]:
    """
    Process uploaded document: OCR, validation, accounting integration.

    Args:
        document_id: UUID of the document to process

    Returns:
        Processing result with status and details

    Raises:
        DocumentProcessingError: On processing failures
        Retry: On retryable errors
    """
    start_time = time.time()
    task_id = self.request.id

    logger.info(
        "Starting document processing",
        document_id=document_id,
        task_id=task_id,
        attempt=self.request.retries + 1,
    )

    try:
        # Import here to avoid circular imports
        import asyncio

        return asyncio.run(_process_document_async(document_id, task_id, start_time))

    except Exception as e:
        duration = time.time() - start_time

        logger.error(
            "Document processing failed",
            document_id=document_id,
            task_id=task_id,
            error=str(e),
            duration_seconds=duration,
            attempt=self.request.retries + 1,
        )

        # Update document status to failed
        try:
            import asyncio
            asyncio.run(_update_document_on_error(document_id, str(e)))
        except Exception as update_error:
            logger.error(
                "Failed to update document on error",
                document_id=document_id,
                update_error=str(update_error),
            )

        # Send error notification
        try:
            import asyncio
            asyncio.run(_send_error_notification(document_id, str(e), self.request.retries + 1))
        except Exception as notification_error:
            logger.error(
                "Failed to send error notification",
                document_id=document_id,
                notification_error=str(notification_error),
            )

        # Determine if we should retry
        if self.request.retries < self.max_retries:
            logger.info(
                "Retrying document processing",
                document_id=document_id,
                retry_count=self.request.retries + 1,
                max_retries=self.max_retries,
            )
            raise self.retry(exc=e, countdown=60 * (2 ** self.request.retries))
        else:
            logger.error(
                "Max retries exceeded for document processing",
                document_id=document_id,
                max_retries=self.max_retries,
            )
            raise DocumentProcessingError(f"Processing failed after {self.max_retries} retries: {e}")


@celery_app.task(
    bind=True,
    autoretry_for=(DocumentProcessingError,),
    retry_backoff=True,
    max_retries=2,
    default_retry_delay=30,
)
def process_manual_review(self, document_id: str, manual_review_data: dict[str, Any]) -> dict[str, Any]:
    """
    Handle document that requires manual review.

    Args:
        document_id: UUID of the document
        manual_review_data: Manual review metadata

    Returns:
        Manual review processing result
    """
    logger.info(
        "Processing manual review",
        document_id=document_id,
        priority=manual_review_data.get("priority", 3),
        fallback_reason=manual_review_data.get("fallback_reason"),
    )

    try:
        import asyncio
        return asyncio.run(_process_manual_review_async(document_id, manual_review_data))

    except Exception as e:
        logger.error(
            "Manual review processing failed",
            document_id=document_id,
            error=str(e),
        )

        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=30)
        else:
            return {
                "status": "failed",
                "error": str(e),
                "document_id": document_id,
            }


async def _process_document_async(document_id: str, task_id: str, start_time: float) -> dict[str, Any]:
    """Async document processing logic."""
    async with get_async_session_context() as session:
        # Get document from database
        document = await _get_document(session, document_id)
        if not document:
            raise DocumentProcessingError(f"Document not found: {document_id}")

        # Update status to processing
        await _update_document_status(session, document, "processing")

        try:
            # Step 1: OCR text extraction
            logger.info("Starting OCR extraction", document_id=document_id)
            ocr_service = get_ocr_service()
            extracted_data = await ocr_service.extract_payment_data(document.file_path)

            # Step 2: Validation
            logger.info("Starting validation", document_id=document_id)
            validator = ValidationService()
            is_valid, validation_errors = validator.validate_extracted_data(extracted_data)

            # Step 3: Check if fallback is needed
            fallback_processor = FallbackProcessor()
            should_fallback = fallback_processor.should_fallback_to_manual_review(
                extracted_data, validation_errors
            )

            if should_fallback:
                # Send to manual review
                await _handle_manual_review(
                    session, document, extracted_data, validation_errors, fallback_processor
                )
                return {
                    "status": "manual_review",
                    "document_id": document_id,
                    "extracted_fields": len([
                        f for f in extracted_data.model_dump().values() if f is not None
                    ]),
                    "validation_errors": len(validation_errors),
                }

            # Step 4: Send to accounting system
            if is_valid and extracted_data.amount and extracted_data.payment_date:
                logger.info("Sending to accounting system", document_id=document_id)
                accounting_success = await _send_to_accounting(document, extracted_data)
            else:
                accounting_success = False
                logger.warning(
                    "Skipping accounting integration due to validation errors",
                    document_id=document_id,
                    validation_errors=len(validation_errors),
                )

            # Step 5: Update document with results
            await _update_document_with_results(
                session, document, extracted_data, validation_errors,
                "success" if is_valid and accounting_success else "failed",
                accounting_success
            )

            duration = time.time() - start_time

            logger.info(
                "Document processing completed",
                document_id=document_id,
                task_id=task_id,
                status="success" if is_valid and accounting_success else "failed",
                duration_seconds=duration,
                accounting_posted=accounting_success,
            )

            return {
                "status": "success" if is_valid and accounting_success else "failed",
                "document_id": document_id,
                "extracted_data": extracted_data.model_dump(),
                "validation_errors": [e.model_dump() for e in validation_errors],
                "accounting_posted": accounting_success,
                "duration_seconds": duration,
            }

        except Exception as e:
            await _update_document_status(session, document, "failed", str(e))
            raise DocumentProcessingError(f"Processing failed: {e}") from e


async def _process_manual_review_async(
    document_id: str, manual_review_data: dict[str, Any]
) -> dict[str, Any]:
    """Async manual review processing."""
    async with get_async_session_context() as session:
        document = await _get_document(session, document_id)
        if not document:
            raise DocumentProcessingError(f"Document not found: {document_id}")

        # Send notification
        async with NotificationService() as notification_service:
            await notification_service.send_manual_review_notification(
                document_id=document_id,
                filename=document.filename,
                fallback_reason=manual_review_data.get("fallback_reason", "Unknown"),
                priority=manual_review_data.get("priority", 3),
                estimated_review_time=manual_review_data.get("estimated_review_time", 10),
            )

        return {
            "status": "notification_sent",
            "document_id": document_id,
            "manual_review_data": manual_review_data,
        }


async def _get_document(session: AsyncSession, document_id: str) -> Document | None:
    """Get document by ID."""
    from sqlalchemy import select

    result = await session.execute(
        select(Document).where(Document.id == UUID(document_id))
    )
    return result.scalar_one_or_none()


async def _update_document_status(
    session: AsyncSession,
    document: Document,
    status: str,
    error: str | None = None
) -> None:
    """Update document status."""
    document.status = status
    document.processing_attempts += 1
    if error:
        document.last_error = error
    await session.commit()


async def _update_document_with_results(
    session: AsyncSession,
    document: Document,
    extracted_data: ExtractedData,
    validation_errors: list,
    status: str,
    accounting_posted: bool,
) -> None:
    """Update document with processing results."""
    document.status = status
    document.extracted_data = extracted_data.model_dump()
    document.validation_errors = [e.model_dump() for e in validation_errors]
    document.accounting_posted = accounting_posted
    document.processed_at = datetime.utcnow()
    await session.commit()


async def _handle_manual_review(
    session: AsyncSession,
    document: Document,
    extracted_data: ExtractedData,
    validation_errors: list,
    fallback_processor: FallbackProcessor,
) -> None:
    """Handle document requiring manual review."""
    document.status = "manual_review"
    document.extracted_data = extracted_data.model_dump()
    document.validation_errors = [e.model_dump() for e in validation_errors]
    await session.commit()

    # Prepare manual review data
    manual_review_data = fallback_processor.prepare_manual_review_data(
        document, extracted_data, validation_errors
    )

    # Schedule manual review processing
    process_manual_review.delay(str(document.id), manual_review_data)


async def _send_to_accounting(document: Document, extracted_data: ExtractedData) -> bool:
    """Send data to accounting system."""
    if not all([extracted_data.inn, extracted_data.amount, extracted_data.payment_date]):
        logger.warning(
            "Incomplete data for accounting",
            document_id=str(document.id),
            has_inn=extracted_data.inn is not None,
            has_amount=extracted_data.amount is not None,
            has_date=extracted_data.payment_date is not None,
        )
        return False

    try:
        posting = AccountingPosting(
            document_id=document.id,
            amount=extracted_data.amount,
            currency=extracted_data.currency,
            payment_date=extracted_data.payment_date,
            debit_account="51",  # Cash account
            credit_account="62",  # Accounts receivable
            description=extracted_data.payment_purpose or "Payment processing",
            company_inn=extracted_data.inn,
            company_name=extracted_data.company_name or "Unknown company",
        )

        async with AccountingClient() as client:
            response = await client.create_posting(posting)

            if response.success:
                logger.info(
                    "Accounting posting successful",
                    document_id=str(document.id),
                    posting_id=response.posting_id,
                )
                return True
            else:
                logger.error(
                    "Accounting posting failed",
                    document_id=str(document.id),
                    errors=response.errors,
                    message=response.message,
                )
                return False

    except Exception as e:
        logger.error(
            "Accounting integration error",
            document_id=str(document.id),
            error=str(e),
        )
        return False


async def _update_document_on_error(document_id: str, error: str) -> None:
    """Update document status on error."""
    async with get_async_session_context() as session:
        document = await _get_document(session, document_id)
        if document:
            await _update_document_status(session, document, "failed", error)


async def _send_error_notification(document_id: str, error: str, attempts: int) -> None:
    """Send error notification."""
    async with get_async_session_context() as session:
        document = await _get_document(session, document_id)
        if document:
            async with NotificationService() as notification_service:
                await notification_service.send_processing_error_notification(
                    document_id=document_id,
                    filename=document.filename,
                    error_message=error,
                    processing_attempts=attempts,
                )
