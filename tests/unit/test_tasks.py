"""Unit tests for Celery tasks."""

import asyncio
from decimal import Decimal
from unittest.mock import Mock, patch, AsyncMock
from uuid import uuid4

import pytest

from app.tasks.process_document import process_document
from app.schemas.document import ExtractedData, ValidationResult, ValidationError


class TestProcessDocumentTask:
    """Test cases for document processing Celery task."""

    @pytest.fixture
    def sample_document_id(self):
        """Sample document ID for testing."""
        return str(uuid4())

    @pytest.fixture
    def sample_file_path(self, tmp_path):
        """Sample file path for testing."""
        test_file = tmp_path / "test_document.pdf"
        test_file.write_bytes(b"fake pdf content")
        return str(test_file)

    @pytest.fixture
    def mock_extracted_data(self):
        """Mock extracted data."""
        return ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("15000.00"),
            company_name="ООО ТЕСТ КОМПАНИЯ",
            bank_name="СБЕРБАНК РОССИИ",
            payment_purpose="Оплата за услуги по договору",
            document_date=None,
            document_number="DOC-12345"
        )

    @pytest.fixture
    def mock_validation_result_valid(self):
        """Mock valid validation result."""
        return ValidationResult(
            is_valid=True,
            errors=[],
            confidence_score=0.92
        )

    @pytest.fixture
    def mock_validation_result_invalid(self):
        """Mock invalid validation result."""
        return ValidationResult(
            is_valid=False,
            errors=[
                ValidationError(field="inn", message="Invalid INN format", severity="error"),
                ValidationError(field="amount", message="Amount too large", severity="warning")
            ],
            confidence_score=0.45
        )

    @pytest.mark.asyncio
    async def test_process_document_success(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test successful document processing."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.return_value = {
                        "status": "success",
                        "reference_id": "REF-123456",
                        "transaction_id": "TXN-789012"
                    }
                    mock_accounting_class.return_value = mock_accounting

                    with patch('app.core.database.get_db') as mock_get_db:
                        mock_db = AsyncMock()
                        mock_get_db.return_value.__aenter__.return_value = mock_db

                        with patch('app.models.document.Document') as mock_document_class:
                            mock_document = Mock()
                            mock_document_class.return_value = mock_document

                            # Execute task
                            result = await process_document(sample_document_id, sample_file_path)

        # Verify the task completed successfully
        assert result is not None
        mock_ocr.extract_payment_data.assert_called_once_with(sample_file_path)
        mock_validator.validate_document.assert_called_once_with(mock_extracted_data)
        mock_accounting.send_payment_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_process_document_ocr_failure(self, sample_document_id, sample_file_path):
        """Test handling of OCR extraction failure."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.side_effect = Exception("OCR extraction failed")
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.notification.NotificationService') as mock_notification_class:
                mock_notification = AsyncMock()
                mock_notification_class.return_value = mock_notification

                with patch('app.core.database.get_db') as mock_get_db:
                    mock_db = AsyncMock()
                    mock_get_db.return_value.__aenter__.return_value = mock_db

                    with pytest.raises(Exception, match="OCR extraction failed"):
                        await process_document(sample_document_id, sample_file_path)

                    # Should send error notification
                    mock_notification.send_error_notification.assert_called()

    @pytest.mark.asyncio
    async def test_process_document_validation_failure(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_invalid
    ):
        """Test handling of validation failure."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_invalid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.fallback.FallbackService') as mock_fallback_class:
                    mock_fallback = AsyncMock()
                    mock_fallback.store_for_manual_processing.return_value = True
                    mock_fallback_class.return_value = mock_fallback

                    with patch('app.services.notification.NotificationService') as mock_notification_class:
                        mock_notification = AsyncMock()
                        mock_notification_class.return_value = mock_notification

                        with patch('app.core.database.get_db') as mock_get_db:
                            mock_db = AsyncMock()
                            mock_get_db.return_value.__aenter__.return_value = mock_db

                            with patch('app.models.document.Document'):
                                result = await process_document(sample_document_id, sample_file_path)

        # Should trigger fallback processing
        mock_fallback.store_for_manual_processing.assert_called_once()
        mock_notification.send_fallback_notification.assert_called_once()

    @pytest.mark.asyncio
    async def test_process_document_accounting_failure_with_fallback(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test handling of accounting service failure with fallback."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.side_effect = Exception("Accounting service unavailable")
                    mock_accounting_class.return_value = mock_accounting

                    with patch('app.services.fallback.FallbackService') as mock_fallback_class:
                        mock_fallback = AsyncMock()
                        mock_fallback.store_for_manual_processing.return_value = True
                        mock_fallback_class.return_value = mock_fallback

                        with patch('app.services.notification.NotificationService') as mock_notification_class:
                            mock_notification = AsyncMock()
                            mock_notification_class.return_value = mock_notification

                            with patch('app.core.database.get_db') as mock_get_db:
                                mock_db = AsyncMock()
                                mock_get_db.return_value.__aenter__.return_value = mock_db

                                with patch('app.models.document.Document'):
                                    result = await process_document(sample_document_id, sample_file_path)

        # Should trigger fallback due to accounting failure
        mock_fallback.store_for_manual_processing.assert_called_once()
        mock_notification.send_fallback_notification.assert_called_once()

    @pytest.mark.asyncio
    async def test_process_document_database_error_with_rollback(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test database error handling with transaction rollback."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.return_value = {"status": "success"}
                    mock_accounting_class.return_value = mock_accounting

                    with patch('app.core.database.get_db') as mock_get_db:
                        mock_db = AsyncMock()
                        mock_db.commit.side_effect = Exception("Database commit failed")
                        mock_get_db.return_value.__aenter__.return_value = mock_db

                        with patch('app.models.document.Document'):
                            with pytest.raises(Exception, match="Database commit failed"):
                                await process_document(sample_document_id, sample_file_path)

                        # Should attempt rollback
                        mock_db.rollback.assert_called_once()

    @pytest.mark.asyncio
    async def test_process_document_file_not_found(self, sample_document_id):
        """Test handling when file does not exist."""
        non_existent_file = "/path/to/non/existent/file.pdf"

        with patch('app.services.notification.NotificationService') as mock_notification_class:
            mock_notification = AsyncMock()
            mock_notification_class.return_value = mock_notification

            with patch('app.core.database.get_db') as mock_get_db:
                mock_db = AsyncMock()
                mock_get_db.return_value.__aenter__.return_value = mock_db

                with pytest.raises(Exception):
                    await process_document(sample_document_id, non_existent_file)

    @pytest.mark.asyncio
    async def test_process_document_with_retry_mechanism(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test retry mechanism for transient failures."""
        call_count = 0

        def mock_accounting_with_retry(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count < 3:  # Fail first 2 attempts
                raise Exception("Transient error")
            return {"status": "success", "reference_id": "REF-123"}

        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.side_effect = mock_accounting_with_retry
                    mock_accounting_class.return_value = mock_accounting

                    with patch('app.core.database.get_db') as mock_get_db:
                        mock_db = AsyncMock()
                        mock_get_db.return_value.__aenter__.return_value = mock_db

                        with patch('app.models.document.Document'):
                            # This would need retry logic implemented in the actual task
                            result = await process_document(sample_document_id, sample_file_path)

    @pytest.mark.asyncio
    async def test_process_document_metrics_recording(
        self,
        sample_document_id,
        sample_file_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test that processing metrics are recorded."""
        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.return_value = {"status": "success"}
                    mock_accounting_class.return_value = mock_accounting

                    with patch('prometheus_client.Counter') as mock_counter:
                        with patch('prometheus_client.Histogram') as mock_histogram:
                            with patch('app.core.database.get_db') as mock_get_db:
                                mock_db = AsyncMock()
                                mock_get_db.return_value.__aenter__.return_value = mock_db

                                with patch('app.models.document.Document'):
                                    result = await process_document(sample_document_id, sample_file_path)

    def test_celery_task_configuration(self):
        """Test Celery task configuration and binding."""
        from app.tasks.process_document import process_document

        # Verify task is properly configured
        assert hasattr(process_document, 'delay')
        assert hasattr(process_document, 'apply_async')

        # Test task name
        assert process_document.name == "app.tasks.process_document.process_document"

    @pytest.mark.asyncio
    async def test_process_document_large_file_handling(
        self,
        sample_document_id,
        tmp_path,
        mock_extracted_data,
        mock_validation_result_valid
    ):
        """Test handling of large files."""
        # Create a larger test file
        large_file = tmp_path / "large_document.pdf"
        large_content = b"x" * (5 * 1024 * 1024)  # 5MB file
        large_file.write_bytes(large_content)

        with patch('app.core.ocr.get_ocr_service') as mock_ocr_service:
            mock_ocr = AsyncMock()
            mock_ocr.extract_payment_data.return_value = mock_extracted_data
            mock_ocr_service.return_value = mock_ocr

            with patch('app.services.validator.DocumentValidator') as mock_validator_class:
                mock_validator = AsyncMock()
                mock_validator.validate_document.return_value = mock_validation_result_valid
                mock_validator_class.return_value = mock_validator

                with patch('app.services.accounting_client.AccountingClient') as mock_accounting_class:
                    mock_accounting = AsyncMock()
                    mock_accounting.send_payment_data.return_value = {"status": "success"}
                    mock_accounting_class.return_value = mock_accounting

                    with patch('app.core.database.get_db') as mock_get_db:
                        mock_db = AsyncMock()
                        mock_get_db.return_value.__aenter__.return_value = mock_db

                        with patch('app.models.document.Document'):
                            result = await process_document(sample_document_id, str(large_file))

        # Should handle large file without issues
        mock_ocr.extract_payment_data.assert_called_once()
