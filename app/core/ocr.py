"""OCR service with EasyOCR for text extraction from payment documents."""

import asyncio
import hashlib
import re
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import easyocr
import numpy as np
from PIL import Image

from app.core.config import settings
from app.core.logger import get_logger
from app.schemas.document import ExtractedData

logger = get_logger(__name__)


class OCRError(Exception):
    """OCR processing error."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        """Initialize OCR error with message and optional details."""
        super().__init__(message)
        self.message = message
        self.details = details or {}


class OCRService:
    """Service for OCR text extraction and data parsing."""

    def __init__(self) -> None:
        """Initialize OCR service."""
        self._reader: easyocr.Reader | None = None
        self._cache: dict[str, dict[str, Any]] = {}

    @property
    def reader(self) -> easyocr.Reader:
        """Get or create EasyOCR reader instance."""
        if self._reader is None:
            try:
                self._reader = easyocr.Reader(
                    settings.ocr_languages,
                    gpu=False,  # Set to True if GPU is available
                    verbose=False,
                    model_storage_directory="/app/.easyocr",
                )
                logger.info("EasyOCR reader initialized", languages=settings.ocr_languages)
            except Exception as e:
                logger.error("Failed to initialize EasyOCR reader", error=str(e))
                raise OCRError(f"Failed to initialize OCR reader: {e}") from e
        return self._reader

    async def extract_text(self, file_path: str | Path) -> str:
        """Extract text from image or PDF file."""
        file_path = Path(file_path)

        if not file_path.exists():
            raise OCRError(f"File not found: {file_path}")

        # Generate cache key based on file content
        cache_key = await self._get_file_hash(file_path)

        # Check cache first
        if cache_key in self._cache:
            cached_result = self._cache[cache_key]
            if datetime.now().timestamp() - cached_result["timestamp"] < settings.ocr_cache_ttl:
                logger.info("Using cached OCR result", file_path=str(file_path))
                return cached_result["text"]

        try:
            # Process file based on type
            if file_path.suffix.lower() == '.pdf':
                text = await self._extract_from_pdf(file_path)
            else:
                text = await self._extract_from_image(file_path)

            # Cache result
            self._cache[cache_key] = {
                "text": text,
                "timestamp": datetime.now().timestamp(),
            }

            logger.info(
                "OCR extraction completed",
                file_path=str(file_path),
                text_length=len(text),
            )
            return text

        except Exception as e:
            logger.error("OCR extraction failed", file_path=str(file_path), error=str(e))
            raise OCRError(f"OCR extraction failed: {e}") from e

    async def extract_payment_data(self, file_path: str | Path) -> ExtractedData:
        """Extract structured payment data from document."""
        text = await self.extract_text(file_path)

        try:
            data = self._parse_payment_data(text)
            logger.info("Payment data extraction completed", file_path=str(file_path))
            return data
        except Exception as e:
            logger.error("Payment data parsing failed", error=str(e))
            raise OCRError(f"Payment data parsing failed: {e}") from e

    async def _extract_from_image(self, file_path: Path) -> str:
        """Extract text from image file."""

        def _process_image() -> str:
            # Load and preprocess image
            image = cv2.imread(str(file_path))
            if image is None:
                raise OCRError(f"Cannot load image: {file_path}")

            # Preprocess image for better OCR accuracy
            processed_image = self._preprocess_image(image)

            # Extract text using EasyOCR
            results = self.reader.readtext(processed_image, detail=0)
            return ' '.join(results)

        # Run OCR in thread pool to avoid blocking
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _process_image)

    async def _extract_from_pdf(self, file_path: Path) -> str:
        """Extract text from PDF file (first page only)."""
        try:
            from pdf2image import convert_from_path
        except ImportError:
            raise OCRError("pdf2image library is required for PDF processing")

        def _process_pdf() -> str:
            # Convert first page to image
            pages = convert_from_path(str(file_path), first_page=1, last_page=1)
            if not pages:
                raise OCRError("No pages found in PDF")

            # Convert PIL image to numpy array
            image_array = np.array(pages[0])

            # Preprocess and extract text
            processed_image = self._preprocess_image(image_array)
            results = self.reader.readtext(processed_image, detail=0)
            return ' '.join(results)

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _process_pdf)

    def _preprocess_image(self, image: np.ndarray) -> np.ndarray:
        """Preprocess image for better OCR accuracy."""
        # Convert to grayscale if needed
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image

        # Apply noise reduction
        denoised = cv2.medianBlur(gray, 3)

        # Apply adaptive thresholding
        thresh = cv2.adaptiveThreshold(
            denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
        )

        # Apply morphological operations to clean up
        kernel = np.ones((1, 1), np.uint8)
        cleaned = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)

        return cleaned

    def _parse_payment_data(self, text: str) -> ExtractedData:
        """Parse payment data from extracted text."""
        text_upper = text.upper()

        # Extract different fields using regex patterns
        inn = self._extract_inn(text)
        kpp = self._extract_kpp(text)
        bik = self._extract_bik(text)
        account_number = self._extract_account_number(text)
        amount = self._extract_amount(text)
        payment_date = self._extract_date(text)
        company_name = self._extract_company_name(text, text_upper)
        bank_name = self._extract_bank_name(text, text_upper)
        payment_purpose = self._extract_payment_purpose(text, text_upper)
        document_number = self._extract_document_number(text)

        return ExtractedData(
            inn=inn,
            kpp=kpp,
            bik=bik,
            account_number=account_number,
            amount=amount,
            payment_date=payment_date,
            company_name=company_name,
            bank_name=bank_name,
            payment_purpose=payment_purpose,
            document_number=document_number,
        )

    def _extract_inn(self, text: str) -> str | None:
        """Extract INN from text."""
        patterns = [
            r'ИНН[:\s]*(\d{10,12})',
            r'инн[:\s]*(\d{10,12})',
            r'ИНН[:\s]+(\d{10,12})',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                inn = match.group(1)
                if len(inn) in (10, 12):
                    return inn
        return None

    def _extract_kpp(self, text: str) -> str | None:
        """Extract KPP from text."""
        patterns = [
            r'КПП[:\s]*(\d{9})',
            r'кпп[:\s]*(\d{9})',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1)
        return None

    def _extract_bik(self, text: str) -> str | None:
        """Extract BIK from text."""
        patterns = [
            r'БИК[:\s]*(\d{9})',
            r'бик[:\s]*(\d{9})',
            r'БИК\s+(\d{9})',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                bik = match.group(1)
                if bik.startswith('04'):  # Valid Russian BIK
                    return bik
        return None

    def _extract_account_number(self, text: str) -> str | None:
        """Extract bank account number from text."""
        patterns = [
            r'(?:р/?с|счет|сч\.|account)[:\s]*(\d{20})',
            r'(\d{20})',  # Just 20 digits
        ]

        for pattern in patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            for match in matches:
                if len(match) == 20:
                    return match
        return None

    def _extract_amount(self, text: str) -> Decimal | None:
        """Extract payment amount from text."""
        patterns = [
            r'(?:сумма|sum|amount)[:\s]*(\d+[,.]?\d*)',
            r'(\d+[,.]?\d*)\s*(?:руб|rub|₽)',
            r'(?:к\s*доплате|итого)[:\s]*(\d+[,.]?\d*)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                amount_str = match.group(1).replace(',', '.')
                try:
                    amount = Decimal(amount_str)
                    if amount > 0:
                        return amount
                except (ValueError, OverflowError):
                    continue
        return None

    def _extract_date(self, text: str) -> datetime | None:
        """Extract payment date from text."""
        patterns = [
            r'(\d{1,2}[.-]\d{1,2}[.-]\d{4})',
            r'(\d{4}[.-]\d{1,2}[.-]\d{1,2})',
            r'(\d{1,2}\s+\w+\s+\d{4})',
        ]

        for pattern in patterns:
            matches = re.findall(pattern, text)
            for match in matches:
                try:
                    # Try different date formats
                    for date_format in ('%d.%m.%Y', '%d-%m-%Y', '%Y-%m-%d', '%Y.%m.%d'):
                        try:
                            return datetime.strptime(match, date_format)
                        except ValueError:
                            continue
                except ValueError:
                    continue
        return None

    def _extract_company_name(self, text: str, text_upper: str) -> str | None:
        """Extract company name from text."""
        # Look for patterns that might indicate company names
        patterns = [
            r'(?:получатель|плательщик)[:\s]+(.*?)(?:\n|ИНН|КПП|$)',
            r'(?:ООО|ОАО|ЗАО|ИП|АО)\s+([^,\n]+)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                company_name = match.group(1).strip()
                if len(company_name) > 3:
                    return company_name
        return None

    def _extract_bank_name(self, text: str, text_upper: str) -> str | None:
        """Extract bank name from text."""
        patterns = [
            r'(?:банк|bank)[:\s]+(.*?)(?:\n|БИК|$)',
            r'([А-ЯЁ\s]+\s+БАНК)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                bank_name = match.group(1).strip()
                if len(bank_name) > 3:
                    return bank_name
        return None

    def _extract_payment_purpose(self, text: str, text_upper: str) -> str | None:
        """Extract payment purpose from text."""
        patterns = [
            r'(?:назначение|purpose)[:\s]+(.*?)(?:\n|$)',
            r'(?:за\s+)(.*?)(?:\n|$)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                purpose = match.group(1).strip()
                if len(purpose) > 5:
                    return purpose
        return None

    def _extract_document_number(self, text: str) -> str | None:
        """Extract document number from text."""
        patterns = [
            r'(?:№|номер|number)[:\s]*(\d+)',
            r'документ[:\s]*(\d+)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1)
        return None

    async def _get_file_hash(self, file_path: Path) -> str:
        """Generate SHA-256 hash of file content."""
        hash_sha256 = hashlib.sha256()

        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha256.update(chunk)

        return hash_sha256.hexdigest()


@lru_cache()
def get_ocr_service() -> OCRService:
    """Get cached OCR service instance."""
    return OCRService()
