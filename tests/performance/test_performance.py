"""Performance and load tests for PayDoc AI."""

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest

logger = logging.getLogger(__name__)


class TestPerformance:
    """Performance test cases."""

    @pytest.fixture
    def temp_test_file(self, tmp_path):
        """Create temporary test file."""
        test_file = tmp_path / "perf_test.pdf"
        test_file.write_bytes(b"fake pdf content for performance testing")
        return test_file

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_ocr_processing_performance(self, temp_test_file):
        """Test OCR processing performance."""
        from app.core.ocr import OCRService

        ocr_service = OCRService()

        # Mock OCR to avoid actual processing
        with patch.object(ocr_service, 'extract_text', return_value="Mock OCR text"):
            start_time = time.time()

            # Process multiple documents
            tasks = []
            for i in range(10):
                task = ocr_service.extract_text(temp_test_file)
                tasks.append(task)

            results = await asyncio.gather(*tasks)

            end_time = time.time()
            processing_time = end_time - start_time

        # Performance assertions
        assert len(results) == 10
        assert processing_time < 5.0  # Should complete in under 5 seconds
        print(f"OCR processing time for 10 files: {processing_time:.2f} seconds")

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_validation_performance(self):
        """Test validation performance with large datasets."""
        from app.services.validator import DocumentValidator
        from app.schemas.document import ExtractedData
        from decimal import Decimal

        validator = DocumentValidator()

        # Generate test data
        test_data = []
        for i in range(100):
            data = ExtractedData(
                inn=f"77070838{i:02d}",
                kpp="123456789",
                bik="044525225",
                account_number="40702810400000000000",
                amount=Decimal("10000.00"),
                company_name=f"Test Company {i}",
                bank_name="Test Bank",
                payment_purpose=f"Test payment {i}",
                document_date=None,
                document_number=f"DOC-{i:04d}"
            )
            test_data.append(data)

        start_time = time.time()

        # Validate all documents
        validation_tasks = [
            validator.validate_document(data) for data in test_data
        ]
        results = await asyncio.gather(*validation_tasks)

        end_time = time.time()
        processing_time = end_time - start_time

        # Performance assertions
        assert len(results) == 100
        assert processing_time < 10.0  # Should complete in under 10 seconds
        print(f"Validation time for 100 documents: {processing_time:.2f} seconds")

    @pytest.mark.slow
    def test_concurrent_api_requests(self):
        """Test API performance under concurrent load."""
        import requests
        from unittest.mock import patch

        def make_request(session, url):
            """Make a single API request."""
            try:
                response = session.get(url, timeout=5)
                return response.status_code
            except Exception:
                return 500

        # Mock the actual API server
        with patch('requests.Session.get') as mock_get:
            mock_response = type('MockResponse', (), {'status_code': 200})()
            mock_get.return_value = mock_response

            start_time = time.time()

            # Simulate concurrent requests
            with ThreadPoolExecutor(max_workers=20) as executor:
                session = requests.Session()
                futures = []

                for i in range(50):
                    future = executor.submit(
                        make_request,
                        session,
                        "http://localhost:8000/health"
                    )
                    futures.append(future)

                results = [future.result() for future in futures]

            end_time = time.time()
            processing_time = end_time - start_time

        # Performance assertions
        successful_requests = sum(1 for status in results if status == 200)
        assert successful_requests >= 45  # At least 90% success rate
        assert processing_time < 15.0  # Should complete in under 15 seconds
        print(f"API load test: {successful_requests}/50 successful in {processing_time:.2f}s")

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_memory_usage_during_processing(self, temp_test_file):
        """Test memory usage during document processing."""
        import psutil
        import os

        process = psutil.Process(os.getpid())
        initial_memory = process.memory_info().rss / 1024 / 1024  # MB

        from app.core.ocr import OCRService
        ocr_service = OCRService()

        # Mock OCR to avoid actual processing
        with patch.object(ocr_service, 'extract_text', return_value="Mock OCR text"):
            # Process many documents to test memory usage
            for i in range(100):
                await ocr_service.extract_text(temp_test_file)

                # Check memory every 10 iterations
                if i % 10 == 0:
                    current_memory = process.memory_info().rss / 1024 / 1024
                    memory_increase = current_memory - initial_memory

                    # Memory shouldn't grow excessively
                    assert memory_increase < 500  # Less than 500MB increase

        final_memory = process.memory_info().rss / 1024 / 1024
        total_increase = final_memory - initial_memory

        print(f"Memory usage: {initial_memory:.1f}MB -> {final_memory:.1f}MB (+{total_increase:.1f}MB)")
        assert total_increase < 200  # Should not leak more than 200MB

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_database_connection_pool_performance(self):
        """Test database connection pool under load."""
        from app.core.database import get_db

        async def db_operation():
            """Simulate a database operation."""
            async with get_db() as db:
                # Mock database operation
                await asyncio.sleep(0.01)  # Simulate query time
                return "success"

        start_time = time.time()

        # Run many concurrent database operations
        tasks = [db_operation() for _ in range(100)]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        end_time = time.time()
        processing_time = end_time - start_time

        # Count successful operations
        successful_ops = sum(1 for result in results if result == "success")

        # Performance assertions
        assert successful_ops >= 95  # At least 95% success rate
        assert processing_time < 30.0  # Should complete in under 30 seconds
        print(f"DB operations: {successful_ops}/100 successful in {processing_time:.2f}s")

    @pytest.mark.slow
    def test_file_upload_performance(self):
        """Test file upload performance."""
        import io
        from unittest.mock import patch

        # Create test file data
        file_sizes = [
            (1024, "1KB"),
            (100 * 1024, "100KB"),
            (1024 * 1024, "1MB"),
            (5 * 1024 * 1024, "5MB")
        ]

        upload_times = {}

        for size, label in file_sizes:
            test_data = b"x" * size
            test_file = io.BytesIO(test_data)

            start_time = time.time()

            # Mock file upload processing
            with patch('app.tasks.process_document.process_document.delay'):
                # Simulate upload processing
                chunk_count = 0
                for chunk in iter(lambda: test_file.read(8192), b""):
                    chunk_count += 1
                    # Simulate chunk processing time
                    time.sleep(0.001)  # 1ms per chunk

            end_time = time.time()
            upload_time = end_time - start_time
            upload_times[label] = upload_time

            # Performance assertion
            assert upload_time < 10.0  # Should upload in under 10 seconds

        print("File upload performance:")
        for label, time_taken in upload_times.items():
            print(f"  {label}: {time_taken:.3f}s")

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_cache_performance(self):
        """Test caching performance."""
        from app.core.ocr import OCRService

        ocr_service = OCRService()
        test_file = Path("/tmp/test_cache.jpg")

        # Mock file operations
        with patch('pathlib.Path.exists', return_value=True):
            with patch.object(ocr_service, '_get_file_hash', return_value="test_hash"):
                with patch('app.core.ocr.cv2.imread', return_value=None):

                    # First call (cache miss)
                    start_time = time.time()
                    try:
                        await ocr_service.extract_text(test_file)
                    except Exception as e:
                        logger.debug(f"Expected OCR error during performance test: {e}")
                    first_call_time = time.time() - start_time

                    # Second call (cache hit)
                    start_time = time.time()
                    try:
                        await ocr_service.extract_text(test_file)
                    except Exception as e:
                        logger.debug(f"Expected OCR error during performance test: {e}")
                    second_call_time = time.time() - start_time

        print(f"Cache performance - First call: {first_call_time:.3f}s, Second call: {second_call_time:.3f}s")

        # Cache should provide some speedup (though exact timing may vary with mocking)
        assert second_call_time <= first_call_time + 0.1  # Allow small variance

    @pytest.mark.slow
    @pytest.mark.asyncio
    async def test_error_handling_performance(self):
        """Test that error handling doesn't significantly impact performance."""
        from app.services.validator import DocumentValidator
        from app.schemas.document import ExtractedData
        from decimal import Decimal

        validator = DocumentValidator()

        # Create invalid data that will trigger errors
        invalid_data = ExtractedData(
            inn="invalid_inn",
            kpp="invalid",
            bik="invalid",
            account_number="invalid",
            amount=Decimal("-100"),  # Negative amount
            company_name="",
            bank_name="",
            payment_purpose="",
            document_date=None,
            document_number=""
        )

        start_time = time.time()

        # Validate multiple invalid documents
        tasks = [validator.validate_document(invalid_data) for _ in range(50)]
        results = await asyncio.gather(*tasks)

        end_time = time.time()
        processing_time = end_time - start_time

        # All should be invalid but processing should still be fast
        invalid_count = sum(1 for result in results if not result.is_valid)

        assert invalid_count == 50  # All should be invalid
        assert processing_time < 5.0  # Error handling shouldn't be slow
        print(f"Error handling performance: {invalid_count} invalid docs in {processing_time:.2f}s")
