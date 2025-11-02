"""Fallback processing logic for manual review."""

from typing import Any

from app.core.logger import get_logger
from app.models.document import Document
from app.schemas.document import ExtractedData, ValidationError

logger = get_logger(__name__)


class FallbackProcessor:
    """Service for handling documents that require manual review."""

    def should_fallback_to_manual_review(
        self,
        extracted_data: ExtractedData,
        validation_errors: list[ValidationError],
    ) -> bool:
        """
        Determine if document should go to manual review.

        Criteria:
        - Less than 3 key fields extracted
        - Critical validation errors
        - Amount exceeds automatic processing threshold
        """
        # Count extracted key fields
        key_fields = {"inn", "amount", "payment_date", "bik", "account_number"}
        extracted_count = sum(
            1 for field in key_fields
            if getattr(extracted_data, field, None) is not None
        )

        # Critical error types that require manual review
        critical_errors = [
            error for error in validation_errors
            if self._is_critical_error(error)
        ]

        # High amount threshold for manual review
        amount_threshold_exceeded = (
            extracted_data.amount is not None and
            extracted_data.amount > 1_000_000  # 1M RUB
        )

        should_fallback = (
            extracted_count < 3 or
            len(critical_errors) > 0 or
            amount_threshold_exceeded
        )

        logger.info(
            "Fallback decision made",
            should_fallback=should_fallback,
            extracted_count=extracted_count,
            critical_errors_count=len(critical_errors),
            amount_threshold_exceeded=amount_threshold_exceeded,
            amount=str(extracted_data.amount) if extracted_data.amount else None,
        )

        return should_fallback

    def prepare_manual_review_data(
        self,
        document: Document,
        extracted_data: ExtractedData,
        validation_errors: list[ValidationError],
    ) -> dict[str, Any]:
        """Prepare data structure for manual review queue."""
        return {
            "document_id": str(document.id),
            "filename": document.filename,
            "file_path": document.file_path,
            "extracted_data": extracted_data.model_dump() if extracted_data else None,
            "validation_errors": [error.model_dump() for error in validation_errors],
            "fallback_reason": self._determine_fallback_reason(extracted_data, validation_errors),
            "priority": self._calculate_priority(extracted_data, validation_errors),
            "estimated_review_time": self._estimate_review_time(extracted_data, validation_errors),
        }

    def _is_critical_error(self, error: ValidationError) -> bool:
        """Determine if validation error is critical."""
        critical_fields = {"inn", "amount", "bik"}
        critical_messages = [
            "неверная контрольная сумма",
            "превышает максимально допустимое значение",
            "некорректный формат",
        ]

        return (
            error.field in critical_fields or
            any(msg in error.message.lower() for msg in critical_messages)
        )

    def _determine_fallback_reason(
        self,
        extracted_data: ExtractedData,
        validation_errors: list[ValidationError],
    ) -> str:
        """Determine the primary reason for fallback."""
        if validation_errors:
            critical_errors = [e for e in validation_errors if self._is_critical_error(e)]
            if critical_errors:
                return f"Критические ошибки валидации: {len(critical_errors)}"

        # Count extracted fields
        key_fields = {"inn", "amount", "payment_date", "bik", "account_number"}
        extracted_count = sum(
            1 for field in key_fields
            if getattr(extracted_data, field, None) is not None
        )

        if extracted_count < 3:
            return f"Недостаточно ключевых полей: {extracted_count}/5"

        if extracted_data.amount and extracted_data.amount > 1_000_000:
            return f"Превышен лимит автообработки: {extracted_data.amount}"

        return "Неопределенная причина"

    def _calculate_priority(
        self,
        extracted_data: ExtractedData,
        validation_errors: list[ValidationError],
    ) -> int:
        """
        Calculate review priority (1-5, where 5 is highest).

        Higher priority for:
        - Large amounts
        - Critical validation errors
        - Complete data with minor issues
        """
        priority = 3  # Default medium priority

        # Amount-based priority
        if extracted_data.amount:
            if extracted_data.amount > 5_000_000:  # 5M+
                priority += 2
            elif extracted_data.amount > 1_000_000:  # 1M-5M
                priority += 1
            elif extracted_data.amount < 10_000:  # < 10K
                priority -= 1

        # Error-based priority
        critical_errors = [e for e in validation_errors if self._is_critical_error(e)]
        if len(critical_errors) > 2:
            priority += 1
        elif len(validation_errors) == 0:
            priority += 1  # Clean data should be reviewed quickly

        # Data completeness-based priority
        key_fields = {"inn", "amount", "payment_date", "bik", "account_number"}
        extracted_count = sum(
            1 for field in key_fields
            if getattr(extracted_data, field, None) is not None
        )

        if extracted_count >= 4:  # Almost complete
            priority += 1
        elif extracted_count <= 1:  # Very incomplete
            priority -= 1

        return max(1, min(5, priority))  # Clamp to 1-5 range

    def _estimate_review_time(
        self,
        extracted_data: ExtractedData,
        validation_errors: list[ValidationError],
    ) -> int:
        """Estimate manual review time in minutes."""
        base_time = 5  # Base 5 minutes

        # Add time for each missing key field
        key_fields = {"inn", "amount", "payment_date", "bik", "account_number"}
        missing_count = sum(
            1 for field in key_fields
            if getattr(extracted_data, field, None) is None
        )
        base_time += missing_count * 2

        # Add time for validation errors
        base_time += len(validation_errors) * 1

        # Add time for complex documents (high amounts)
        if extracted_data.amount and extracted_data.amount > 1_000_000:
            base_time += 5

        return base_time
