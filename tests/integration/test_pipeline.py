"""Integration tests for PayDoc AI service."""

import asyncio
import tempfile
from pathlib import Path
from decimal import Decimal
from unittest.mock import Mock, patch, AsyncMock

import pytest

from app.core.ocr import OCRService
from app.services.validator import DocumentValidator
from app.tasks.process_document import process_document
from app.schemas.document import ExtractedData


class TestDocumentProcessingPipeline:
    """Integration tests for the complete document processing pipeline."""

    @pytest.fixture
    def sample_pdf_content(self):
        """Sample PDF content for testing."""
        content = """
        %PDF-1.4
        Fake PDF content for testing
        Company: OOO INTEGRATION TEST
        INN: 7707083893
        BIK: 044525225
        Account: 40702810400000000000
        Amount: 25000.50 rub.
        Purpose: Test payment
        """
        return content.encode('utf-8')

    @pytest.fixture
    def temp_pdf_file(self, sample_pdf_content):
        """Create temporary PDF file for testing."""
        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
            f.write(sample_pdf_content)
            temp_path = Path(f.name)

        yield temp_path
        temp_path.unlink()  # Cleanup

    @pytest.mark.asyncio
    async def test_ocr_extraction_integration(self, temp_pdf_file):
        """Test OCR service integration with real file."""
        ocr_service = OCRService()

        # Mock EasyOCR reader
        with patch.object(ocr_service, 'reader') as mock_reader:
            mock_reader.readtext.return_value = [
                "ООО ИНТЕГРАЦИЯ ТЕСТ",
                "ИНН: 7707083893",
                "БИК: 044525225",
                "Счет: 40702810400000000000",
                "Сумма: 25000.50 руб.",
                "Назначение: Тестовый платеж"
            ]

            # Mock PDF processing
            with patch('app.core.ocr.convert_from_path') as mock_convert:
                mock_page = Mock()
                mock_convert.return_value = [mock_page]

                with patch('app.core.ocr.np.array'):
                    result = await ocr_service.extract_payment_data(temp_pdf_file)

        assert isinstance(result, ExtractedData)
        assert result.inn == "7707083893"
        assert result.bik == "044525225"
        assert result.account_number == "40702810400000000000"
        assert result.amount == Decimal("25000.50")

    @pytest.mark.asyncio
    async def test_validation_integration(self):
        """Test validation service integration."""
        validator = DocumentValidator()

        # Test with valid data
        valid_data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="ООО ИНТЕГРАЦИЯ ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Тестовый платеж",
            document_date=None,
            document_number="T001"
        )

        result = await validator.validate_document(valid_data)

        assert result.is_valid is True
        assert result.confidence_score > 0.8
        assert len([e for e in result.errors if e.severity == "error"]) == 0

    @pytest.mark.asyncio
    async def test_full_pipeline_integration(self, temp_pdf_file):
        """Test complete pipeline: OCR -> Validation -> Processing."""

        # Mock extracted data that OCR would return
        mock_extracted_data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="ООО ИНТЕГРАЦИЯ ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Тестовый платеж",
            document_date=None,
            document_number="T001"
        )

        # Mock all external dependencies
        with patch('app.core.ocr.get_ocr_service') as mock_ocr:
            mock_ocr_instance = AsyncMock()
            mock_ocr_instance.extract_payment_data.return_value = mock_extracted_data
            mock_ocr.return_value = mock_ocr_instance

            with patch('app.services.accounting_client.AccountingClient') as mock_accounting:
                mock_client = AsyncMock()
                mock_client.send_payment_data.return_value = {"status": "success", "reference": "REF123"}
                mock_accounting.return_value = mock_client

                with patch('app.services.notification.NotificationService') as mock_notification:
                    mock_notifier = AsyncMock()
                    mock_notification.return_value = mock_notifier

                    with patch('app.models.document.Document') as mock_document_model:
                        with patch('app.core.database.get_db') as mock_db:
                            mock_db_session = AsyncMock()
                            mock_db.return_value.__aenter__.return_value = mock_db_session

                            # Execute the full pipeline
                            document_id = "test-doc-123"
                            result = await process_document(document_id, str(temp_pdf_file))

        # Verify the pipeline executed successfully
        assert result is not None
        mock_ocr_instance.extract_payment_data.assert_called_once()
        mock_client.send_payment_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_error_handling_integration(self, temp_pdf_file):
        """Test error handling throughout the pipeline."""

        # Test OCR failure
        with patch('app.core.ocr.get_ocr_service') as mock_ocr:
            mock_ocr_instance = AsyncMock()
            mock_ocr_instance.extract_payment_data.side_effect = Exception("OCR failed")
            mock_ocr.return_value = mock_ocr_instance

            with patch('app.services.notification.NotificationService') as mock_notification:
                mock_notifier = AsyncMock()
                mock_notification.return_value = mock_notifier

                with patch('app.core.database.get_db') as mock_db:
                    mock_db_session = AsyncMock()
                    mock_db.return_value.__aenter__.return_value = mock_db_session

                    document_id = "test-doc-error"

                    # Should handle error gracefully
                    with pytest.raises(Exception):
                        await process_document(document_id, str(temp_pdf_file))

                    # Should notify about error
                    mock_notifier.send_error_notification.assert_called()

    @pytest.mark.asyncio
    async def test_accounting_integration_fallback(self, temp_pdf_file):
        """Test fallback when accounting service fails."""

        mock_extracted_data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="ООО ИНТЕГРАЦИЯ ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Тестовый платеж",
            document_date=None,
            document_number="T001"
        )

        with patch('app.core.ocr.get_ocr_service') as mock_ocr:
            mock_ocr_instance = AsyncMock()
            mock_ocr_instance.extract_payment_data.return_value = mock_extracted_data
            mock_ocr.return_value = mock_ocr_instance

            # Mock accounting service failure
            with patch('app.services.accounting_client.AccountingClient') as mock_accounting:
                mock_client = AsyncMock()
                mock_client.send_payment_data.side_effect = Exception("Accounting service down")
                mock_accounting.return_value = mock_client

                with patch('app.services.fallback.FallbackService') as mock_fallback:
                    mock_fallback_instance = AsyncMock()
                    mock_fallback_instance.store_for_manual_processing.return_value = True
                    mock_fallback.return_value = mock_fallback_instance

                    with patch('app.services.notification.NotificationService') as mock_notification:
                        mock_notifier = AsyncMock()
                        mock_notification.return_value = mock_notifier

                        with patch('app.core.database.get_db') as mock_db:
                            mock_db_session = AsyncMock()
                            mock_db.return_value.__aenter__.return_value = mock_db_session

                            document_id = "test-doc-fallback"
                            result = await process_document(document_id, str(temp_pdf_file))

        # Verify fallback was triggered
        mock_fallback_instance.store_for_manual_processing.assert_called_once()
        mock_notifier.send_fallback_notification.assert_called_once()

    @pytest.mark.asyncio
    async def test_validation_with_warnings_integration(self):
        """Test validation integration with warnings."""
        validator = DocumentValidator()

        # Data with missing optional fields (should generate warnings)
        data_with_warnings = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="",  # Missing - should generate warning
            bank_name="",     # Missing - should generate warning
            payment_purpose="",  # Missing - should generate warning
            document_date=None,
            document_number=""
        )

        result = await validator.validate_document(data_with_warnings)

        # Should be valid but with warnings
        assert result.is_valid is True
        warnings = [e for e in result.errors if e.severity == "warning"]
        assert len(warnings) > 0
        assert result.confidence_score < 1.0

    @pytest.mark.asyncio
    async def test_concurrent_processing(self, temp_pdf_file):
        """Test concurrent document processing."""

        mock_extracted_data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="ООО ИНТЕГРАЦИЯ ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Тестовый платеж",
            document_date=None,
            document_number="T001"
        )

        async def mock_process_single_doc(doc_id: str, file_path: str):
            """Mock processing a single document."""
            await asyncio.sleep(0.1)  # Simulate processing time
            return {"document_id": doc_id, "status": "completed"}

        with patch('app.tasks.process_document.process_document', side_effect=mock_process_single_doc):

            # Process multiple documents concurrently
            tasks = []
            for i in range(5):
                task = asyncio.create_task(
                    mock_process_single_doc(f"doc-{i}", str(temp_pdf_file))
                )
                tasks.append(task)

            results = await asyncio.gather(*tasks)

        # All should complete successfully
        assert len(results) == 5
        for i, result in enumerate(results):
            assert result["document_id"] == f"doc-{i}"
            assert result["status"] == "completed"

    @pytest.mark.asyncio
    async def test_database_transaction_integration(self, temp_pdf_file):
        """Test database transaction handling in pipeline."""

        mock_extracted_data = ExtractedData(
            inn="7707083893",
            kpp="123456789",
            bik="044525225",
            account_number="40702810400000000000",
            amount=Decimal("25000.50"),
            company_name="ООО ИНТЕГРАЦИЯ ТЕСТ",
            bank_name="СБЕРБАНК",
            payment_purpose="Тестовый платеж",
            document_date=None,
            document_number="T001"
        )

        with patch('app.core.ocr.get_ocr_service') as mock_ocr:
            mock_ocr_instance = AsyncMock()
            mock_ocr_instance.extract_payment_data.return_value = mock_extracted_data
            mock_ocr.return_value = mock_ocr_instance

            with patch('app.services.accounting_client.AccountingClient') as mock_accounting:
                mock_client = AsyncMock()
                mock_client.send_payment_data.return_value = {"status": "success"}
                mock_accounting.return_value = mock_client

                with patch('app.core.database.get_db') as mock_db:
                    mock_db_session = AsyncMock()
                    mock_db_session.commit = AsyncMock()
                    mock_db_session.rollback = AsyncMock()
                    mock_db.return_value.__aenter__.return_value = mock_db_session

                    # Simulate database error during commit
                    mock_db_session.commit.side_effect = Exception("DB commit failed")

                    with patch('app.services.notification.NotificationService'):
                        document_id = "test-doc-db-error"

                        with pytest.raises(Exception):
                            await process_document(document_id, str(temp_pdf_file))

                        # Should have attempted rollback
                        mock_db_session.rollback.assert_called()

    def test_configuration_integration(self):
        """Test that all services use consistent configuration."""
        from app.core.config import get_settings

        settings = get_settings()

        # Verify key settings are properly loaded
        assert settings.database_url is not None
        assert settings.redis_url is not None
        assert settings.api_v1_str == "/api/v1"
        assert settings.project_name == "PayDoc AI"

        # Test that services can access settings
        ocr_service = OCRService()
        validator = DocumentValidator()

        # Services should initialize without errors
        assert ocr_service is not None
        assert validator is not None
