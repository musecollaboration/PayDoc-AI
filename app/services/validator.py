"""Document validation service."""

import logging
import re
from decimal import Decimal
from typing import List, Optional

from app.schemas.document import ExtractedData, ValidationResult, ValidationError

logger = logging.getLogger(__name__)


class DocumentValidator:
    """Service for validating extracted document data."""

    def __init__(self):
        self.inn_weights_10 = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        self.inn_weights_12_1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        self.inn_weights_12_2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]

    async def validate_document(self, data: ExtractedData) -> ValidationResult:
        """
        Validate extracted document data.

        Args:
            data: Extracted document data

        Returns:
            Validation result with errors and confidence score
        """
        try:
            errors = []

            # Validate required fields
            errors.extend(self._validate_required_fields(data))

            # Validate data formats
            errors.extend(self._validate_data_formats(data))

            # Validate cross-references
            errors.extend(self._validate_cross_references(data))

            # Validate business rules
            errors.extend(self._validate_business_rules(data))

            # Calculate confidence score
            confidence_score = self._calculate_confidence_score(data, errors)

            # Document is valid if no critical errors
            is_valid = not any(error.severity == "error" for error in errors)

            return ValidationResult(
                is_valid=is_valid,
                errors=errors,
                confidence_score=confidence_score
            )

        except Exception as e:
            logger.error(f"Validation failed: {e}")
            return ValidationResult(
                is_valid=False,
                errors=[self._format_validation_error(
                    "validation", f"Validation failed: {str(e)}", "error"
                )],
                confidence_score=0.0
            )

    def _validate_required_fields(self, data: ExtractedData) -> List[ValidationError]:
        """Validate that required fields are present."""
        errors = []

        if not data.inn:
            errors.append(self._format_validation_error(
                "inn", "ИНН обязателен для заполнения", "error"
            ))

        if not data.bik:
            errors.append(self._format_validation_error(
                "bik", "БИК обязателен для заполнения", "error"
            ))

        if not data.account_number:
            errors.append(self._format_validation_error(
                "account_number", "Номер счета обязателен для заполнения", "error"
            ))

        if not data.amount or data.amount <= 0:
            errors.append(self._format_validation_error(
                "amount", "Сумма должна быть больше нуля", "error"
            ))

        if not self._validate_string_not_empty(data.company_name):
            errors.append(self._format_validation_error(
                "company_name", "Название компании рекомендуется заполнить", "warning"
            ))

        return errors

    def _validate_data_formats(self, data: ExtractedData) -> List[ValidationError]:
        """Validate data format compliance."""
        errors = []

        # Validate INN
        if data.inn and not self._validate_inn(data.inn):
            errors.append(self._format_validation_error(
                "inn", "Неверный формат ИНН", "error"
            ))

        # Validate KPP
        if data.kpp and not self._validate_kpp(data.kpp):
            errors.append(self._format_validation_error(
                "kpp", "Неверный формат КПП", "error"
            ))

        # Validate BIK
        if data.bik and not self._validate_bik(data.bik):
            errors.append(self._format_validation_error(
                "bik", "Неверный формат БИК", "error"
            ))

        # Validate account number
        if data.account_number and not self._validate_account_number(data.account_number):
            errors.append(self._format_validation_error(
                "account_number", "Неверный формат номера счета", "error"
            ))

        # Validate amount
        if data.amount is not None and not self._validate_amount(data.amount):
            errors.append(self._format_validation_error(
                "amount", "Неверная сумма", "error"
            ))

        return errors

    def _validate_cross_references(self, data: ExtractedData) -> List[ValidationError]:
        """Validate cross-references between fields."""
        errors = []

        # Check BIK-account correlation (basic check)
        if data.bik and data.account_number:
            if not self._validate_bik_account_correlation(data.bik, data.account_number):
                errors.append(self._format_validation_error(
                    "bik_account", "БИК и номер счета могут быть несовместимы", "warning"
                ))

        return errors

    def _validate_business_rules(self, data: ExtractedData) -> List[ValidationError]:
        """Validate business-specific rules."""
        errors = []

        # Large amount warning
        if data.amount and data.amount > Decimal("500000.00"):
            errors.append(self._format_validation_error(
                "amount", "Большая сумма платежа", "warning"
            ))

        # Missing purpose warning
        if not self._validate_string_not_empty(data.payment_purpose):
            errors.append(self._format_validation_error(
                "payment_purpose", "Рекомендуется указать назначение платежа", "warning"
            ))

        return errors

    def _calculate_confidence_score(self, data: ExtractedData, errors: List[ValidationError]) -> float:
        """Calculate confidence score based on data completeness and errors."""
        total_fields = 10
        filled_fields = 0

        # Count filled fields
        if data.inn:
            filled_fields += 1
        if data.kpp:
            filled_fields += 1
        if data.bik:
            filled_fields += 1
        if data.account_number:
            filled_fields += 1
        if data.amount:
            filled_fields += 1
        if self._validate_string_not_empty(data.company_name):
            filled_fields += 1
        if self._validate_string_not_empty(data.bank_name):
            filled_fields += 1
        if self._validate_string_not_empty(data.payment_purpose):
            filled_fields += 1
        if data.document_date:
            filled_fields += 1
        if self._validate_string_not_empty(data.document_number):
            filled_fields += 1

        # Base score from field completeness
        completeness_score = filled_fields / total_fields

        # Penalize for errors
        error_penalty = 0
        for error in errors:
            if error.severity == "error":
                error_penalty += 0.2
            elif error.severity == "warning":
                error_penalty += 0.05

        final_score = max(0.0, completeness_score - error_penalty)
        return round(final_score, 2)

    def _validate_inn(self, inn: Optional[str]) -> bool:
        """Validate Russian INN (Individual Taxpayer Number)."""
        if not inn or not isinstance(inn, str):
            return False

        # Remove spaces and check length
        inn = inn.replace(" ", "")
        if len(inn) not in [10, 12] or not inn.isdigit():
            return False

        return self._validate_inn_checksum(inn)

    def _validate_inn_checksum(self, inn: str) -> bool:
        """Validate INN checksum."""
        if len(inn) == 10:
            return self._calculate_inn_checksum_10(inn) == int(inn[9])
        elif len(inn) == 12:
            checksums = self._calculate_inn_checksum_12(inn)
            return checksums[0] == int(inn[10]) and checksums[1] == int(inn[11])
        return False

    def _calculate_inn_checksum_10(self, inn: str) -> int:
        """Calculate checksum for 10-digit INN."""
        checksum = sum(int(inn[i]) * self.inn_weights_10[i] for i in range(9))
        return (checksum % 11) % 10

    def _calculate_inn_checksum_12(self, inn: str) -> List[int]:
        """Calculate checksums for 12-digit INN."""
        checksum1 = sum(int(inn[i]) * self.inn_weights_12_1[i] for i in range(10))
        checksum1 = (checksum1 % 11) % 10

        checksum2 = sum(int(inn[i]) * self.inn_weights_12_2[i] for i in range(11))
        checksum2 = (checksum2 % 11) % 10

        return [checksum1, checksum2]

    def _validate_kpp(self, kpp: Optional[str]) -> bool:
        """Validate Russian KPP (Tax Registration Reason Code)."""
        if not kpp or not isinstance(kpp, str):
            return False

        kpp = kpp.replace(" ", "")
        return len(kpp) == 9 and kpp.isdigit()

    def _validate_bik(self, bik: Optional[str]) -> bool:
        """Validate Russian BIK (Bank Identification Code)."""
        if not bik or not isinstance(bik, str):
            return False

        bik = bik.replace(" ", "")
        return (len(bik) == 9 and
                bik.isdigit() and
                bik.startswith(('04', '05')))

    def _validate_account_number(self, account: Optional[str]) -> bool:
        """Validate Russian bank account number."""
        if not account or not isinstance(account, str):
            return False

        account = account.replace(" ", "")
        return len(account) == 20 and account.isdigit()

    def _validate_amount(self, amount: Optional[Decimal]) -> bool:
        """Validate payment amount."""
        if amount is None:
            return False
        return isinstance(amount, Decimal) and amount > 0

    def _validate_string_not_empty(self, value: Optional[str]) -> bool:
        """Validate that string is not empty or None."""
        return value is not None and isinstance(value, str) and value.strip() != ""

    def _validate_bik_account_correlation(self, bik: str, account: str) -> bool:
        """Basic validation of BIK-account correlation."""
        # This is a simplified check - in production, you'd use bank databases
        return len(bik) == 9 and len(account) == 20

    def _format_validation_error(self, field: str, message: str, severity: str) -> ValidationError:
        """Format validation error."""
        return ValidationError(
            field=field,
            message=message,
            severity=severity
        )
