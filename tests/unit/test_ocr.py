"""Unit tests for OCR service."""

import pytest
from pathlib import Path
from unittest.mock import Mock, patch, AsyncMock
from decimal import Decimal
from datetime import datetime

from app.core.ocr import OCRService, OCRError, get_ocr_service
from app.schemas.document import ExtractedData


class TestOCRService:
    """Test cases for OCR service."""

    @pytest.fixture
    def ocr_service(self):
        """Create OCR service instance for testing."""
        return OCRService()

    @pytest.fixture
    def mock_easyocr_reader(self):
        """Mock EasyOCR reader."""
        with patch('app.core.ocr.easyocr.Reader') as mock_reader_class:
            mock_reader = Mock()
            mock_reader_class.return_value = mock_reader
            yield mock_reader

    @pytest.fixture
    def sample_ocr_text(self):
        """Sample OCR extracted text."""
        return """
        ООО "ТЕСТ КОМПАНИЯ"
        ИНН: 7707083893
        КПП: 123456789
        БИК: 044525225
        Расчетный счет: 40702810400000000000
        Сумма: 15000.50 руб.
        Назначение платежа: Оплата за услуги
        Дата: 15.10.2023
        Документ №: 12345
        """

    def test_ocr_service_singleton(self):
        """Test that get_ocr_service returns singleton."""
        service1 = get_ocr_service()
        service2 = get_ocr_service()
        assert service1 is service2

    @pytest.mark.asyncio
    async def test_extract_text_file_not_found(self, ocr_service):
        """Test OCR with non-existent file."""
        with pytest.raises(OCRError, match="File not found"):
            await ocr_service.extract_text("nonexistent.pdf")

    @pytest.mark.asyncio
    async def test_extract_text_image_success(self, ocr_service, mock_easyocr_reader, tmp_path):
        """Test successful OCR text extraction from image."""
        # Create temporary image file
        test_file = tmp_path / "test.jpg"
        test_file.write_bytes(b"fake image data")

        # Mock OCR results
        mock_easyocr_reader.readtext.return_value = ["Sample", "OCR", "Text"]

        with patch('app.core.ocr.cv2.imread') as mock_imread:
            mock_imread.return_value = Mock()  # Mock image array

            with patch.object(ocr_service, 'reader', mock_easyocr_reader):
                result = await ocr_service.extract_text(test_file)

        assert result == "Sample OCR Text"
        mock_easyocr_reader.readtext.assert_called_once()

    @pytest.mark.asyncio
    async def test_extract_text_caching(self, ocr_service, mock_easyocr_reader, tmp_path):
        """Test that OCR results are cached."""
        test_file = tmp_path / "test.jpg"
        test_file.write_bytes(b"fake image data")

        mock_easyocr_reader.readtext.return_value = ["Cached", "Text"]

        with patch('app.core.ocr.cv2.imread') as mock_imread:
            mock_imread.return_value = Mock()

            with patch.object(ocr_service, 'reader', mock_easyocr_reader):
                # First call
                result1 = await ocr_service.extract_text(test_file)
                # Second call should use cache
                result2 = await ocr_service.extract_text(test_file)

        assert result1 == result2 == "Cached Text"
        # OCR should only be called once due to caching
        assert mock_easyocr_reader.readtext.call_count == 1

    def test_parse_payment_data_complete(self, ocr_service, sample_ocr_text):
        """Test parsing complete payment data."""
        result = ocr_service._parse_payment_data(sample_ocr_text)

        assert isinstance(result, ExtractedData)
        assert result.inn == "7707083893"
        assert result.kpp == "123456789"
        assert result.bik == "044525225"
        assert result.account_number == "40702810400000000000"
        assert result.amount == Decimal("15000.50")
        assert result.company_name is not None
        assert result.payment_purpose is not None
        assert result.document_number == "12345"

    def test_extract_inn_valid(self, ocr_service):
        """Test INN extraction with valid values."""
        text = "ИНН: 7707083893"
        result = ocr_service._extract_inn(text)
        assert result == "7707083893"

        text = "инн 123456789012"
        result = ocr_service._extract_inn(text)
        assert result == "123456789012"

    def test_extract_inn_invalid(self, ocr_service):
        """Test INN extraction with invalid values."""
        text = "ИНН: 123"  # Too short
        result = ocr_service._extract_inn(text)
        assert result is None

        text = "No INN here"
        result = ocr_service._extract_inn(text)
        assert result is None

    def test_extract_bik_valid(self, ocr_service):
        """Test BIK extraction with valid values."""
        text = "БИК: 044525225"
        result = ocr_service._extract_bik(text)
        assert result == "044525225"

    def test_extract_bik_invalid(self, ocr_service):
        """Test BIK extraction with invalid values."""
        text = "БИК: 123456789"  # Doesn't start with 04
        result = ocr_service._extract_bik(text)
        assert result is None

    def test_extract_amount_valid(self, ocr_service):
        """Test amount extraction with valid values."""
        text = "Сумма: 15000.50 руб"
        result = ocr_service._extract_amount(text)
        assert result == Decimal("15000.50")

        text = "К доплате: 2500,75"
        result = ocr_service._extract_amount(text)
        assert result == Decimal("2500.75")

    def test_extract_amount_invalid(self, ocr_service):
        """Test amount extraction with invalid values."""
        text = "No amount here"
        result = ocr_service._extract_amount(text)
        assert result is None

    def test_extract_date_valid(self, ocr_service):
        """Test date extraction with valid formats."""
        text = "Дата: 15.10.2023"
        result = ocr_service._extract_date(text)
        assert isinstance(result, datetime)
        assert result.day == 15
        assert result.month == 10
        assert result.year == 2023

    def test_extract_account_number_valid(self, ocr_service):
        """Test account number extraction."""
        text = "р/с: 40702810400000000000"
        result = ocr_service._extract_account_number(text)
        assert result == "40702810400000000000"

    def test_extract_account_number_invalid(self, ocr_service):
        """Test account number extraction with invalid length."""
        text = "р/с: 123456789"  # Too short
        result = ocr_service._extract_account_number(text)
        assert result is None

    @pytest.mark.asyncio
    async def test_extract_payment_data_integration(self, ocr_service, tmp_path):
        """Test full payment data extraction flow."""
        test_file = tmp_path / "payment.jpg"
        test_file.write_bytes(b"fake image data")

        sample_text = """
        ООО "ИНТЕГРАЦИЯ ТЕСТ"
        ИНН: 7707083893
        БИК: 044525225
        Сумма: 50000.00 руб.
        """

        with patch.object(ocr_service, 'extract_text', return_value=sample_text):
            result = await ocr_service.extract_payment_data(test_file)

        assert isinstance(result, ExtractedData)
        assert result.inn == "7707083893"
        assert result.bik == "044525225"
        assert result.amount == Decimal("50000.00")

    @pytest.mark.asyncio
    async def test_extract_text_pdf_processing(self, ocr_service, tmp_path):
        """Test PDF processing workflow."""
        test_file = tmp_path / "test.pdf"
        test_file.write_bytes(b"fake pdf data")

        with patch('app.core.ocr.convert_from_path') as mock_convert:
            mock_page = Mock()
            mock_convert.return_value = [mock_page]

            with patch('app.core.ocr.np.array') as mock_array:
                mock_array.return_value = Mock()

                with patch.object(ocr_service, 'reader') as mock_reader:
                    mock_reader.readtext.return_value = ["PDF", "Text"]

                    result = await ocr_service.extract_text(test_file)

        assert result == "PDF Text"
        mock_convert.assert_called_once()

    def test_preprocess_image(self, ocr_service):
        """Test image preprocessing pipeline."""
        import numpy as np

        # Create mock image
        mock_image = np.random.randint(0, 255, (100, 100, 3), dtype=np.uint8)

        with patch('app.core.ocr.cv2') as mock_cv2:
            # Mock OpenCV functions
            mock_cv2.cvtColor.return_value = mock_image[:, :, 0]  # Grayscale
            mock_cv2.medianBlur.return_value = mock_image[:, :, 0]
            mock_cv2.adaptiveThreshold.return_value = mock_image[:, :, 0]
            mock_cv2.morphologyEx.return_value = mock_image[:, :, 0]
            mock_cv2.ones.return_value = np.ones((1, 1), np.uint8)

            result = ocr_service._preprocess_image(mock_image)

            # Verify all preprocessing steps were called
            mock_cv2.cvtColor.assert_called()
            mock_cv2.medianBlur.assert_called()
            mock_cv2.adaptiveThreshold.assert_called()
            mock_cv2.morphologyEx.assert_called()

    @pytest.mark.asyncio
    async def test_get_file_hash(self, ocr_service, tmp_path):
        """Test file hash generation."""
        test_file = tmp_path / "test.txt"
        test_content = b"test content for hashing"
        test_file.write_bytes(test_content)

        hash_result = await ocr_service._get_file_hash(test_file)

        # Verify it's a valid SHA-256 hash
        assert len(hash_result) == 64
        assert all(c in "0123456789abcdef" for c in hash_result)

        # Same content should produce same hash
        hash_result2 = await ocr_service._get_file_hash(test_file)
        assert hash_result == hash_result2

    @pytest.mark.asyncio
    async def test_extract_text_opencv_failure(self, ocr_service, tmp_path):
        """Test handling of OpenCV image loading failure."""
        test_file = tmp_path / "test.jpg"
        test_file.write_bytes(b"invalid image data")

        with patch('app.core.ocr.cv2.imread', return_value=None):
            with pytest.raises(OCRError, match="Cannot load image"):
                await ocr_service.extract_text(test_file)

    def test_extract_company_name(self, ocr_service):
        """Test company name extraction."""
        text = "Получатель: ООО ТЕСТОВАЯ КОМПАНИЯ"
        result = ocr_service._extract_company_name(text, text.upper())
        assert "ООО ТЕСТОВАЯ КОМПАНИЯ" in result

    def test_extract_bank_name(self, ocr_service):
        """Test bank name extraction."""
        text = "Банк: СБЕРБАНК РОССИИ"
        result = ocr_service._extract_bank_name(text, text.upper())
        assert "СБЕРБАНК РОССИИ" in result

    def test_extract_payment_purpose(self, ocr_service):
        """Test payment purpose extraction."""
        text = "Назначение: Оплата за услуги согласно договору"
        result = ocr_service._extract_payment_purpose(text, text.upper())
        assert "Оплата за услуги согласно договору" in result

    def test_extract_document_number(self, ocr_service):
        """Test document number extraction."""
        text = "Документ № 12345"
        result = ocr_service._extract_document_number(text)
        assert result == "12345"

        text = "Номер: 67890"
        result = ocr_service._extract_document_number(text)
        assert result == "67890"


@pytest.mark.asyncio
async def test_ocr_service_error_handling():
    """Test OCR service error handling in various scenarios."""
    service = OCRService()

    # Test initialization error
    with patch('app.core.ocr.easyocr.Reader', side_effect=Exception("Init failed")):
        with pytest.raises(OCRError, match="Failed to initialize OCR reader"):
            _ = service.reader

    # Test file processing error
    with patch.object(service, 'reader', Mock()):
        with patch('builtins.open', side_effect=IOError("File error")):
            with pytest.raises(OCRError, match="OCR extraction failed"):
                await service.extract_text("test.jpg")
