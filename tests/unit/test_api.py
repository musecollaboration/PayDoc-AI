"""Unit tests for FastAPI endpoints."""

import io
import json
from decimal import Decimal
from unittest.mock import Mock, patch, AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import AsyncClient

from app.main import app
from app.schemas.document import ExtractedData, DocumentResponse, ValidationResult, ValidationError


class TestDocumentUploadAPI:
    """Test cases for document upload API."""

    @pytest.fixture
    def client(self):
        """Create test client."""
        return TestClient(app)

    @pytest.fixture
    def async_client(self):
        """Create async test client."""
        return AsyncClient(app=app, base_url="http://test")

    @pytest.fixture
    def mock_extracted_data(self):
        """Mock extracted data."""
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
    def mock_validation_result(self):
        """Mock validation result."""
        return ValidationResult(
            is_valid=True,
            errors=[],
            confidence_score=0.95
        )

    def test_health_check(self, client):
        """Test health check endpoint."""
        response = client.get("/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "healthy"
        assert "timestamp" in data
        assert "version" in data

    def test_upload_document_success(self, client, mock_extracted_data, mock_validation_result):
        """Test successful document upload and processing."""
        # Create test file
        test_file = io.BytesIO(b"fake pdf content")
        test_file.name = "test.pdf"

        with patch('app.tasks.process_document.process_document.delay') as mock_task:
            mock_task.return_value = Mock(id="test-task-id")

            response = client.post(
                "/api/v1/documents/upload",
                files={"file": ("test.pdf", test_file, "application/pdf")}
            )

        assert response.status_code == 202
        data = response.json()
        assert "document_id" in data
        assert data["status"] == "processing"
        assert "task_id" in data

        mock_task.assert_called_once()

    def test_upload_document_invalid_file_type(self, client):
        """Test upload with invalid file type."""
        test_file = io.BytesIO(b"fake content")
        test_file.name = "test.txt"

        response = client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", test_file, "text/plain")}
        )

        assert response.status_code == 400
        data = response.json()
        assert "Invalid file type" in data["detail"]

    def test_upload_document_too_large(self, client):
        """Test upload with file too large."""
        # Create large file content
        large_content = b"x" * (11 * 1024 * 1024)  # 11MB
        test_file = io.BytesIO(large_content)
        test_file.name = "large.pdf"

        response = client.post(
            "/api/v1/documents/upload",
            files={"file": ("large.pdf", test_file, "application/pdf")}
        )

        assert response.status_code == 413

    def test_upload_document_no_file(self, client):
        """Test upload without file."""
        response = client.post("/api/v1/documents/upload")

        assert response.status_code == 422

    def test_get_document_status_processing(self, client):
        """Test getting document status while processing."""
        document_id = str(uuid4())

        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_db = Mock()
            mock_get_db.return_value.__aenter__.return_value = mock_db

            # Mock document not found in DB (still processing)
            mock_db.execute.return_value.scalar_one_or_none.return_value = None

            response = client.get(f"/api/v1/documents/{document_id}/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "processing"

    @pytest.mark.asyncio
    async def test_get_document_status_completed(self, async_client):
        """Test getting document status when completed."""
        document_id = str(uuid4())

        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_db = AsyncMock()
            mock_get_db.return_value.__aenter__.return_value = mock_db

            # Mock completed document
            mock_document = Mock()
            mock_document.id = document_id
            mock_document.status = "completed"
            mock_document.extracted_data = {
                "inn": "7707083893",
                "amount": "10000.00"
            }
            mock_document.validation_result = {
                "is_valid": True,
                "confidence_score": 0.95
            }
            mock_document.created_at = "2023-10-15T10:00:00"
            mock_document.updated_at = "2023-10-15T10:05:00"

            mock_db.execute.return_value.scalar_one_or_none.return_value = mock_document

            async with async_client as client:
                response = await client.get(f"/api/v1/documents/{document_id}/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert "extracted_data" in data
        assert "validation_result" in data

    def test_get_document_status_not_found(self, client):
        """Test getting status for non-existent document."""
        document_id = str(uuid4())

        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_db = Mock()
            mock_get_db.return_value.__aenter__.return_value = mock_db

            mock_db.execute.return_value.scalar_one_or_none.return_value = None

            response = client.get(f"/api/v1/documents/{document_id}/status")

        assert response.status_code == 404

    def test_list_documents(self, client):
        """Test listing documents with pagination."""
        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_db = Mock()
            mock_get_db.return_value.__aenter__.return_value = mock_db

            # Mock documents list
            mock_documents = [Mock(), Mock(), Mock()]
            for i, doc in enumerate(mock_documents):
                doc.id = str(uuid4())
                doc.filename = f"doc{i}.pdf"
                doc.status = "completed"
                doc.created_at = "2023-10-15T10:00:00"

            mock_db.execute.return_value.all.return_value = mock_documents

            response = client.get("/api/v1/documents/?limit=10&offset=0")

        assert response.status_code == 200
        data = response.json()
        assert "documents" in data
        assert len(data["documents"]) == 3

    def test_upload_document_rate_limit(self, client):
        """Test rate limiting on upload endpoint."""
        test_file = io.BytesIO(b"fake pdf content")
        test_file.name = "test.pdf"

        # Make multiple requests to trigger rate limit
        with patch('app.tasks.process_document.process_document.delay'):
            responses = []
            for _ in range(15):  # Exceed rate limit
                test_file.seek(0)  # Reset file position
                response = client.post(
                    "/api/v1/documents/upload",
                    files={"file": ("test.pdf", test_file, "application/pdf")}
                )
                responses.append(response.status_code)

        # Should have some rate limited responses
        assert 429 in responses

    def test_upload_document_with_metadata(self, client):
        """Test upload with additional metadata."""
        test_file = io.BytesIO(b"fake pdf content")
        test_file.name = "test.pdf"

        metadata = {
            "description": "Test document",
            "tags": ["urgent", "payment"]
        }

        with patch('app.tasks.process_document.process_document.delay') as mock_task:
            mock_task.return_value = Mock(id="test-task-id")

            response = client.post(
                "/api/v1/documents/upload",
                files={"file": ("test.pdf", test_file, "application/pdf")},
                data={"metadata": json.dumps(metadata)}
            )

        assert response.status_code == 202

    def test_cors_headers(self, client):
        """Test CORS headers are present."""
        response = client.options("/api/v1/documents/upload")

        assert "Access-Control-Allow-Origin" in response.headers
        assert "Access-Control-Allow-Methods" in response.headers

    def test_prometheus_metrics_endpoint(self, client):
        """Test Prometheus metrics endpoint."""
        response = client.get("/metrics")

        assert response.status_code == 200
        assert "text/plain" in response.headers["content-type"]

        # Check for some expected metrics
        content = response.text
        assert "http_requests_total" in content
        assert "document_processing_duration" in content

    @pytest.mark.asyncio
    async def test_upload_endpoint_async(self, async_client):
        """Test upload endpoint with async client."""
        test_file = io.BytesIO(b"fake pdf content")
        test_file.name = "test.pdf"

        with patch('app.tasks.process_document.process_document.delay') as mock_task:
            mock_task.return_value = Mock(id="test-task-id")

            async with async_client as client:
                response = await client.post(
                    "/api/v1/documents/upload",
                    files={"file": ("test.pdf", test_file, "application/pdf")}
                )

        assert response.status_code == 202

    def test_document_status_validation(self, client):
        """Test document status with validation errors."""
        document_id = str(uuid4())

        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_db = Mock()
            mock_get_db.return_value.__aenter__.return_value = mock_db

            # Mock document with validation errors
            mock_document = Mock()
            mock_document.id = document_id
            mock_document.status = "completed"
            mock_document.validation_result = {
                "is_valid": False,
                "errors": [
                    {"field": "inn", "message": "Invalid INN", "severity": "error"}
                ],
                "confidence_score": 0.3
            }

            mock_db.execute.return_value.scalar_one_or_none.return_value = mock_document

            response = client.get(f"/api/v1/documents/{document_id}/status")

        assert response.status_code == 200
        data = response.json()
        assert data["validation_result"]["is_valid"] is False
        assert len(data["validation_result"]["errors"]) > 0

    def test_upload_with_custom_headers(self, client):
        """Test upload with custom headers."""
        test_file = io.BytesIO(b"fake pdf content")
        test_file.name = "test.pdf"

        headers = {
            "X-Request-ID": "test-request-123",
            "X-Client-Version": "1.0.0"
        }

        with patch('app.tasks.process_document.process_document.delay') as mock_task:
            mock_task.return_value = Mock(id="test-task-id")

            response = client.post(
                "/api/v1/documents/upload",
                files={"file": ("test.pdf", test_file, "application/pdf")},
                headers=headers
            )

        assert response.status_code == 202

    def test_error_handling_database_error(self, client):
        """Test error handling when database is unavailable."""
        document_id = str(uuid4())

        with patch('app.api.endpoints.upload.get_db') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            response = client.get(f"/api/v1/documents/{document_id}/status")

        assert response.status_code == 500

    def test_file_validation_empty_file(self, client):
        """Test upload with empty file."""
        test_file = io.BytesIO(b"")
        test_file.name = "empty.pdf"

        response = client.post(
            "/api/v1/documents/upload",
            files={"file": ("empty.pdf", test_file, "application/pdf")}
        )

        assert response.status_code == 400
        data = response.json()
        assert "File is empty" in data["detail"]

    def test_file_validation_invalid_pdf(self, client):
        """Test upload with invalid PDF content."""
        test_file = io.BytesIO(b"not a real pdf")
        test_file.name = "invalid.pdf"

        with patch('app.tasks.process_document.process_document.delay') as mock_task:
            mock_task.return_value = Mock(id="test-task-id")

            response = client.post(
                "/api/v1/documents/upload",
                files={"file": ("invalid.pdf", test_file, "application/pdf")}
            )

        # Should still accept and let task handler deal with it
        assert response.status_code == 202
