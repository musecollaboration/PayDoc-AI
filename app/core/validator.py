"""Document validation service."""

from typing import Any

from app.core.logger import get_logger
from app.schemas.document import ExtractedData, ValidationError

logger = get_logger(__name__)


class ValidationService:
    """Service for validating extracted document data."""

    # Minimum required fields for successful processing
    REQUIRED_FIELDS = {"inn", "amount", "payment_date"}

    def validate_extracted_data(self, data: ExtractedData) -> tuple[bool, list[ValidationError]]:
        """
        Validate extracted payment data.

        Returns:
            Tuple of (is_valid, validation_errors)
        """
        errors: list[ValidationError] = []

        # Check required fields
        missing_fields = self._check_required_fields(data)
        errors.extend(missing_fields)

        # Validate field formats and values
        format_errors = self._validate_field_formats(data)
        errors.extend(format_errors)

        # Business logic validation
        business_errors = self._validate_business_rules(data)
        errors.extend(business_errors)

        is_valid = len(errors) == 0

        logger.info(
            "Document validation completed",
            is_valid=is_valid,
            error_count=len(errors),
            extracted_fields=self._get_extracted_fields(data),
        )

        return is_valid, errors

    def has_minimum_required_fields(self, data: ExtractedData) -> bool:
        """
        Check if document has minimum required fields for processing.

        If less than 3 key fields are extracted, document goes to manual review.
        """
        extracted_fields = self._get_extracted_fields(data)
        required_count = len(extracted_fields.intersection(self.REQUIRED_FIELDS))

        logger.info(
            "Checking minimum required fields",
            required_count=required_count,
            minimum_required=len(self.REQUIRED_FIELDS),
            extracted_fields=list(extracted_fields),
        )

        return required_count >= len(self.REQUIRED_FIELDS)

    def _check_required_fields(self, data: ExtractedData) -> list[ValidationError]:
        """Check for missing required fields."""
        errors: list[ValidationError] = []

        for field_name in self.REQUIRED_FIELDS:
            field_value = getattr(data, field_name, None)
            if field_value is None:
                errors.append(ValidationError(
                    field=field_name,
                    message=f"Обязательное поле '{field_name}' не найдено",
                    value=None,
                ))

        return errors

    def _validate_field_formats(self, data: ExtractedData) -> list[ValidationError]:
        """Validate field formats and constraints."""
        errors: list[ValidationError] = []

        # INN validation (already handled by Pydantic, but double-check)
        if data.inn and len(data.inn.replace(' ', '')) not in (10, 12):
            errors.append(ValidationError(
                field="inn",
                message="ИНН должен содержать 10 или 12 цифр",
                value=data.inn,
            ))

        # BIK validation
        if data.bik and (len(data.bik) != 9 or not data.bik.startswith('04')):
            errors.append(ValidationError(
                field="bik",
                message="БИК должен содержать 9 цифр и начинаться с '04'",
                value=data.bik,
            ))

        # Account number validation
        if data.account_number and len(data.account_number) != 20:
            errors.append(ValidationError(
                field="account_number",
                message="Номер счета должен содержать 20 цифр",
                value=data.account_number,
            ))

        # Amount validation
        if data.amount and data.amount <= 0:
            errors.append(ValidationError(
                field="amount",
                message="Сумма должна быть больше нуля",
                value=str(data.amount),
            ))

        return errors

    def _validate_business_rules(self, data: ExtractedData) -> list[ValidationError]:
        """Validate business logic rules."""
        errors: list[ValidationError] = []

        # Check if company name and INN are consistent
        if data.company_name and data.inn:
            if len(data.company_name.strip()) < 3:
                errors.append(ValidationError(
                    field="company_name",
                    message="Наименование организации слишком короткое",
                    value=data.company_name,
                ))

        # Check currency validity
        if data.currency and data.currency not in {"RUB", "USD", "EUR"}:
            errors.append(ValidationError(
                field="currency",
                message="Неподдерживаемая валюта",
                value=data.currency,
            ))

        # Check amount limits
        if data.amount and data.amount > 10_000_000:  # 10M limit
            errors.append(ValidationError(
                field="amount",
                message="Сумма превышает максимально допустимое значение",
                value=str(data.amount),
            ))

        return errors

    def _get_extracted_fields(self, data: ExtractedData) -> set[str]:
        """Get set of non-null extracted fields."""
        extracted_fields = set()

        for field_name, field_value in data.model_dump().items():
            if field_value is not None:
                extracted_fields.add(field_name)

        return extracted_fields
