"""Unit tests for document validation."""

import pytest
from decimal import Decimal
from unittest.mock import Mock, patch

from app.services.validator import DocumentValidator, ValidationError
from app.schemas.document import ExtractedData, ValidationError as ValidationErrorSchema


class TestDocumentValidator:
    """Test cases for document validation service."""

    @pytest.fixture
    def validator(self):
        """Create validator instance for testing."""
        return DocumentValidator()

    @pytest.fixture
    def valid_data(self):
        """Valid extracted data for testing."""
        return ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("10000.00"),
            company_name="ООО ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Оплата услуг",
            document_date=None,
            document_number="12345"
        )

    @pytest.fixture
    def invalid_data(self):
        """Invalid extracted data for testing."""
        return ExtractedData(
            inn="123",  # Invalid INN
            kpp="456",  # Invalid KPP
            bik="123456789",  # Invalid BIK
            account_number="123",  # Invalid account
            amount=Decimal("-100"),  # Negative amount
            company_name="",
            bank_name="",
            payment_purpose="",
            document_date=None,
            document_number=""
        )

    def test_validate_inn_valid_10_digits(self, validator):
        """Test INN validation with valid 10-digit INN."""
        assert validator._validate_inn("7707083893") is True

    def test_validate_inn_valid_12_digits(self, validator):
        """Test INN validation with valid 12-digit INN."""
        assert validator._validate_inn("123456789012") is True

    def test_validate_inn_invalid_length(self, validator):
        """Test INN validation with invalid length."""
        assert validator._validate_inn("123") is False
        assert validator._validate_inn("12345678901234") is False

    def test_validate_inn_invalid_characters(self, validator):
        """Test INN validation with non-numeric characters."""
        assert validator._validate_inn("77070838ab") is False

    def test_validate_inn_none(self, validator):
        """Test INN validation with None value."""
        assert validator._validate_inn(None) is False

    def test_validate_kpp_valid(self, validator):
        """Test KPP validation with valid values."""
        assert validator._validate_kpp("123456789") is True

    def test_validate_kpp_invalid(self, validator):
        """Test KPP validation with invalid values."""
        assert validator._validate_kpp("123") is False
        assert validator._validate_kpp("123456789abc") is False
        assert validator._validate_kpp(None) is False

    def test_validate_bik_valid(self, validator):
        """Test BIK validation with valid values."""
        assert validator._validate_bik("044525225") is True

    def test_validate_bik_invalid_length(self, validator):
        """Test BIK validation with invalid length."""
        assert validator._validate_bik("04452522") is False
        assert validator._validate_bik("0445252255") is False

    def test_validate_bik_invalid_prefix(self, validator):
        """Test BIK validation with invalid prefix."""
        assert validator._validate_bik("123456789") is False

    def test_validate_account_number_valid(self, validator):
        """Test account number validation with valid values."""
        assert validator._validate_account_number("40702810400000000000") is True

    def test_validate_account_number_invalid(self, validator):
        """Test account number validation with invalid values."""
        assert validator._validate_account_number("123") is False
        assert validator._validate_account_number("407028104000000000001") is False  # Too long
        assert validator._validate_account_number(None) is False

    def test_validate_amount_valid(self, validator):
        """Test amount validation with valid values."""
        assert validator._validate_amount(Decimal("100.00")) is True
        assert validator._validate_amount(Decimal("0.01")) is True

    def test_validate_amount_invalid(self, validator):
        """Test amount validation with invalid values."""
        assert validator._validate_amount(Decimal("0")) is False
        assert validator._validate_amount(Decimal("-100")) is False
        assert validator._validate_amount(None) is False

    def test_validate_required_fields_valid(self, validator, valid_data):
        """Test required fields validation with valid data."""
        errors = validator._validate_required_fields(valid_data)
        assert len(errors) == 0

    def test_validate_required_fields_missing(self, validator):
        """Test required fields validation with missing data."""
        data = ExtractedData(
            inn=None,
            kpp=None,
            bik=None,
            account_number=None,
            amount=None,
            company_name="",
            bank_name="",
            payment_purpose="",
            document_date=None,
            document_number=""
        )

        errors = validator._validate_required_fields(data)
        assert len(errors) >= 5  # At least 5 required fields missing

    def test_validate_data_formats_valid(self, validator, valid_data):
        """Test data format validation with valid data."""
        errors = validator._validate_data_formats(valid_data)
        assert len(errors) == 0

    def test_validate_data_formats_invalid(self, validator, invalid_data):
        """Test data format validation with invalid data."""
        errors = validator._validate_data_formats(invalid_data)
        assert len(errors) > 0

        error_types = [error.field for error in errors]
        assert "inn" in error_types
        assert "kpp" in error_types
        assert "bik" in error_types
        assert "account_number" in error_types
        assert "amount" in error_types

    @pytest.mark.asyncio
    async def test_validate_document_valid(self, validator, valid_data):
        """Test complete document validation with valid data."""
        result = await validator.validate_document(valid_data)

        assert result.is_valid is True
        assert len(result.errors) == 0
        assert result.confidence_score > 0.5

    @pytest.mark.asyncio
    async def test_validate_document_invalid(self, validator, invalid_data):
        """Test complete document validation with invalid data."""
        result = await validator.validate_document(invalid_data)

        assert result.is_valid is False
        assert len(result.errors) > 0
        assert result.confidence_score < 0.5

    def test_calculate_confidence_score_high(self, validator, valid_data):
        """Test confidence score calculation with complete data."""
        score = validator._calculate_confidence_score(valid_data, [])
        assert score >= 0.8

    def test_calculate_confidence_score_low(self, validator):
        """Test confidence score calculation with incomplete data."""
        data = ExtractedData(
            inn="7707083893",
            kpp=None,
            bik=None,
            account_number=None,
            amount=None,
            company_name="",
            bank_name="",
            payment_purpose="",
            document_date=None,
            document_number=""
        )

        score = validator._calculate_confidence_score(data, [])
        assert score < 0.5

    def test_calculate_confidence_score_with_errors(self, validator, valid_data):
        """Test confidence score calculation with validation errors."""
        errors = [
            ValidationErrorSchema(field="inn", message="Invalid INN", severity="error"),
            ValidationErrorSchema(field="amount", message="Invalid amount", severity="error")
        ]

        score = validator._calculate_confidence_score(valid_data, errors)
        assert score < 0.5

    @pytest.mark.asyncio
    async def test_validate_document_with_warnings(self, validator):
        """Test document validation that produces warnings."""
        data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("10000.00"),
            company_name="",  # Missing company name should generate warning
            bank_name="СБЕРБАНК",
            payment_purpose="Оплата услуг",
            document_date=None,
            document_number="12345"
        )

        result = await validator.validate_document(data)

        # Should still be valid but with warnings
        assert result.is_valid is True
        warnings = [error for error in result.errors if error.severity == "warning"]
        assert len(warnings) > 0

    def test_validate_cross_references(self, validator, valid_data):
        """Test cross-reference validation."""
        errors = validator._validate_cross_references(valid_data)
        assert len(errors) == 0

    def test_validate_business_rules(self, validator, valid_data):
        """Test business rules validation."""
        errors = validator._validate_business_rules(valid_data)
        assert len(errors) == 0

    def test_validate_business_rules_large_amount(self, validator):
        """Test business rules with large amount."""
        data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("1000000.00"),  # Large amount
            company_name="ООО ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Оплата услуг",
            document_date=None,
            document_number="12345"
        )

        errors = validator._validate_business_rules(data)
        # Should generate warning for large amount
        warnings = [error for error in errors if error.severity == "warning"]
        assert len(warnings) > 0

    def test_validate_string_not_empty_valid(self, validator):
        """Test non-empty string validation."""
        assert validator._validate_string_not_empty("Valid string") is True

    def test_validate_string_not_empty_invalid(self, validator):
        """Test empty string validation."""
        assert validator._validate_string_not_empty("") is False
        assert validator._validate_string_not_empty(None) is False
        assert validator._validate_string_not_empty("   ") is False

    @pytest.mark.asyncio
    async def test_validate_document_exception_handling(self, validator, valid_data):
        """Test exception handling in document validation."""
        with patch.object(validator, '_validate_required_fields', side_effect=Exception("Test error")):
            result = await validator.validate_document(valid_data)

            assert result.is_valid is False
            assert len(result.errors) > 0
            error_messages = [error.message for error in result.errors]
            assert any("Validation failed" in msg for msg in error_messages)

    def test_format_validation_error(self, validator):
        """Test validation error formatting."""
        error = validator._format_validation_error("test_field", "Test message", "error")

        assert error.field == "test_field"
        assert error.message == "Test message"
        assert error.severity == "error"

    def test_validate_inn_checksum_10_digits(self, validator):
        """Test INN checksum validation for 10-digit INN."""
        # Valid INN with correct checksum
        valid_inn = "7707083893"
        assert validator._validate_inn_checksum(valid_inn) is True

        # Invalid INN with wrong checksum
        invalid_inn = "7707083894"
        assert validator._validate_inn_checksum(invalid_inn) is False

    def test_validate_inn_checksum_12_digits(self, validator):
        """Test INN checksum validation for 12-digit INN."""
        # For 12-digit INN, we can use a known valid one
        # or mock the checksum calculation
        with patch.object(validator, '_calculate_inn_checksum_12', return_value=[1, 2]):
            assert validator._validate_inn_checksum("123456789012") is True

        with patch.object(validator, '_calculate_inn_checksum_12', return_value=[1, 3]):
            assert validator._validate_inn_checksum("123456789012") is False
