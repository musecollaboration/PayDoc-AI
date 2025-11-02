"""Document upload endpoints."""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logger import get_logger
from app.dependencies.db import get_async_session
from app.models.document import Document
from app.schemas.document import DocumentResponse
from app.tasks.process_document import process_document

logger = get_logger(__name__)

router = APIRouter()

# Rate limiter
limiter = Limiter(key_func=get_remote_address)


@router.post(
    "/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload payment document",
    description="Upload a payment document (PDF, JPG, PNG) for OCR processing and validation",
    responses={
        201: {"description": "Document uploaded successfully"},
        400: {"description": "Invalid file format or size"},
        413: {"description": "File too large"},
        429: {"description": "Rate limit exceeded"},
        422: {"description": "Validation error"},
    },
    openapi_extra={
        "requestBody": {
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "file": {
                                "type": "string",
                                "format": "binary",
                                "description": "Payment document file (PDF, JPG, JPEG, PNG)"
                            }
                        },
                        "required": ["file"]
                    }
                }
            }
        }
    }
)
@limiter.limit(f"{settings.rate_limit_requests}/minute")
async def upload_document(
    request: Request,
    file: Annotated[UploadFile, File(description="Payment document to process")],
    session: AsyncSession = Depends(get_async_session),
) -> DocumentResponse:
    """
    Upload and process a payment document.

    This endpoint:
    1. Validates file format and size
    2. Saves file to disk
    3. Creates database record
    4. Triggers async processing with Celery

    Args:
        request: FastAPI request object (for rate limiting)
        file: Uploaded file
        session: Database session

    Returns:
        DocumentResponse: Created document details

    Raises:
        HTTPException: On validation errors or processing failures
    """
    logger.info(
        "Document upload started",
        filename=file.filename,
        content_type=file.content_type,
        client_ip=request.client.host if request.client else None,
    )

    # Validate file
    await _validate_file(file)

    try:
        # Read file content
        file_content = await file.read()
        file_size = len(file_content)

        # Generate file hash for deduplication
        file_hash = hashlib.sha256(file_content).hexdigest()

        # Check for duplicates
        existing_doc = await _check_duplicate(session, file_hash)
        if existing_doc:
            logger.info(
                "Duplicate document detected",
                filename=file.filename,
                existing_id=str(existing_doc.id),
                file_hash=file_hash,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Duplicate document already exists with ID: {existing_doc.id}",
            )

        # Save file to disk
        file_path = await _save_file(file.filename, file_content)

        # Create document record
        document = Document(
            filename=file.filename or "unknown",
            file_path=str(file_path),
            file_size=file_size,
            content_type=file.content_type or "application/octet-stream",
            file_hash=file_hash,
            status="pending",
        )

        session.add(document)
        await session.commit()
        await session.refresh(document)

        # Trigger async processing
        task = process_document.delay(str(document.id))

        logger.info(
            "Document upload completed",
            document_id=str(document.id),
            filename=file.filename,
            file_size=file_size,
            task_id=task.id,
        )

        return DocumentResponse(
            id=document.id,
            filename=document.filename,
            status=document.status,
            file_size=document.file_size,
            content_type=document.content_type,
            extracted_data=None,
            validation_errors=None,
            processing_attempts=document.processing_attempts,
            accounting_posted=document.accounting_posted,
            created_at=document.created_at,
            updated_at=document.updated_at,
            processed_at=document.processed_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Document upload failed",
            filename=file.filename,
            error=str(e),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during document processing",
        ) from e


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    summary="Get document status",
    description="Get the processing status and results of an uploaded document",
    responses={
        200: {"description": "Document found"},
        404: {"description": "Document not found"},
    },
)
async def get_document(
    document_id: str,
    session: AsyncSession = Depends(get_async_session),
) -> DocumentResponse:
    """
    Get document by ID.

    Args:
        document_id: Document UUID
        session: Database session

    Returns:
        DocumentResponse: Document details

    Raises:
        HTTPException: If document not found
    """
    from sqlalchemy import select
    from uuid import UUID

    try:
        document_uuid = UUID(document_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid document ID format",
        )

    result = await session.execute(
        select(Document).where(Document.id == document_uuid)
    )
    document = result.scalar_one_or_none()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Parse extracted data and validation errors if available
    extracted_data = None
    validation_errors = None

    if document.extracted_data:
        from app.schemas.document import ExtractedData
        try:
            extracted_data = ExtractedData(**document.extracted_data)
        except Exception as e:
            logger.warning(
                "Failed to parse extracted data",
                document_id=document_id,
                error=str(e),
            )

    if document.validation_errors:
        from app.schemas.document import ValidationError
        try:
            validation_errors = [
                ValidationError(**error) for error in document.validation_errors
            ]
        except Exception as e:
            logger.warning(
                "Failed to parse validation errors",
                document_id=document_id,
                error=str(e),
            )

    return DocumentResponse(
        id=document.id,
        filename=document.filename,
        status=document.status,
        file_size=document.file_size,
        content_type=document.content_type,
        extracted_data=extracted_data,
        validation_errors=validation_errors,
        processing_attempts=document.processing_attempts,
        accounting_posted=document.accounting_posted,
        created_at=document.created_at,
        updated_at=document.updated_at,
        processed_at=document.processed_at,
    )


async def _validate_file(file: UploadFile) -> None:
    """
    Validate uploaded file.

    Args:
        file: Uploaded file

    Raises:
        HTTPException: On validation errors
    """
    # Check if file is provided
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No file provided",
        )

    # Check file extension
    file_extension = Path(file.filename).suffix.lower().lstrip('.')
    if file_extension not in settings.allowed_file_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{file_extension}' not allowed. "
            f"Allowed types: {', '.join(settings.allowed_file_types)}",
        )

    # Check content type
    allowed_content_types = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
    }

    expected_content_type = allowed_content_types.get(file_extension)
    if file.content_type and expected_content_type:
        if not file.content_type.startswith(expected_content_type.split('/')[0]):
            logger.warning(
                "Content type mismatch",
                filename=file.filename,
                expected=expected_content_type,
                actual=file.content_type,
            )


async def _check_duplicate(session: AsyncSession, file_hash: str) -> Document | None:
    """Check for duplicate files by hash."""
    from sqlalchemy import select

    result = await session.execute(
        select(Document).where(Document.file_hash == file_hash)
    )
    return result.scalar_one_or_none()


async def _save_file(filename: str | None, content: bytes) -> Path:
    """
    Save uploaded file to disk.

    Args:
        filename: Original filename
        content: File content

    Returns:
        Path: Saved file path

    Raises:
        HTTPException: On save errors
    """
    if not filename:
        filename = "unknown"

    # Create upload directory if it doesn't exist
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)

    # Generate unique filename
    file_extension = Path(filename).suffix
    unique_filename = f"{uuid4()}{file_extension}"
    file_path = upload_dir / unique_filename

    try:
        # Save file
        with open(file_path, "wb") as f:
            f.write(content)

        # Verify file size matches
        if len(content) > settings.max_file_size:
            os.remove(file_path)  # Clean up
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File size {len(content)} bytes exceeds maximum allowed "
                f"size {settings.max_file_size} bytes",
            )

        logger.info(
            "File saved successfully",
            original_filename=filename,
            saved_path=str(file_path),
            file_size=len(content),
        )

        return file_path

    except OSError as e:
        logger.error(
            "Failed to save file",
            filename=filename,
            error=str(e),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save uploaded file",
        ) from e


@router.get(
    "/documents/{document_id}/view",
    summary="View document image",
    description="View the uploaded document image",
    responses={
        200: {"description": "Document image", "content": {"image/*": {}}},
        404: {"description": "Document not found"},
        403: {"description": "File access denied"},
    },
)
@limiter.limit("100/minute")
async def view_document(
    request: Request,
    document_id: str,
    session: Annotated[AsyncSession, Depends(get_async_session)],
) -> FileResponse:
    """
    View document image by document ID.

    Args:
        request: FastAPI request object
        document_id: UUID of the document to view
        session: Database session

    Returns:
        FileResponse: Document image file

    Raises:
        HTTPException: If document not found or file access error
    """
    try:
        # Convert string ID to UUID for validation
        from uuid import UUID
        UUID(document_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid document ID format",
        ) from exc

    # Get document from database
    try:
        from sqlalchemy import select

        stmt = select(Document).where(Document.id == document_id)
        result = await session.execute(stmt)
        document = result.scalar_one_or_none()

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        # Check if file exists
        file_path = Path(document.file_path)
        if not file_path.exists():
            logger.error(
                "Document file not found on disk",
                document_id=document_id,
                file_path=str(file_path),
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document file not found on disk",
            )

        # Return file response for inline display
        return FileResponse(
            path=str(file_path),
            media_type=document.content_type,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Error viewing document",
            document_id=document_id,
            error=str(e),
            client_ip=request.client.host if request.client else None,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error viewing document",
        ) from e


@router.post(
    "/documents/{document_id}/process",
    response_model=DocumentResponse,
    summary="Process document synchronously",
    description="Manually trigger document processing synchronously for testing",
)
async def process_document_sync(
    document_id: str,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
) -> DocumentResponse:
    """Process document synchronously for quick demonstrations."""
    from uuid import UUID

    from sqlalchemy import select

    from app.core.ocr import get_ocr_service
    from app.schemas.document import ExtractedData, ValidationError
    from app.services.validator import DocumentValidator

    document = None

    try:
        try:
            document_uuid = UUID(document_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid document ID format",
            ) from exc

        result = await session.execute(
            select(Document).where(Document.id == document_uuid)
        )
        document = result.scalar_one_or_none()

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        logger.info(
            "Starting synchronous processing",
            document_id=document_id,
            client_ip=request.client.host if request.client else None,
        )

        # Mark document as in-progress and record the attempt before heavy work starts.
        document.status = "processing"
        document.processing_attempts = (document.processing_attempts or 0) + 1
        document.last_error = None
        document.accounting_posted = False
        await session.commit()
        await session.refresh(document)

        # OCR extraction
        ocr_service = get_ocr_service()
        extracted_data = await ocr_service.extract_payment_data(document.file_path)

        # Validation
        validator = DocumentValidator()
        validation_result = await validator.validate_document(extracted_data)

        # Update document with outcomes
        document.extracted_data = json.loads(extracted_data.model_dump_json())
        document.validation_errors = (
            [error.model_dump() for error in validation_result.errors]
            if validation_result.errors
            else None
        )
        document.status = "success" if validation_result.is_valid else "failed"
        document.processed_at = datetime.utcnow()

        await session.commit()
        await session.refresh(document)

        logger.info(
            "Synchronous processing completed",
            document_id=document_id,
            status=document.status,
            is_valid=validation_result.is_valid,
        )

        response_extracted_data = (
            ExtractedData(**document.extracted_data)
            if document.extracted_data
            else None
        )
        response_validation_errors = (
            [ValidationError(**error) for error in document.validation_errors]
            if document.validation_errors
            else None
        )

        return DocumentResponse(
            id=document.id,
            filename=document.filename,
            status=document.status,
            file_size=document.file_size,
            content_type=document.content_type,
            extracted_data=response_extracted_data,
            validation_errors=response_validation_errors,
            processing_attempts=document.processing_attempts,
            accounting_posted=document.accounting_posted,
            created_at=document.created_at,
            updated_at=document.updated_at,
            processed_at=document.processed_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        if session.in_transaction():
            await session.rollback()
        logger.error(
            "Synchronous processing failed",
            document_id=document_id,
            error=str(e),
        )

        if document:
            document.status = "failed"
            document.last_error = str(e)
            document.processed_at = datetime.utcnow()
            await session.commit()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Processing failed: {str(e)}",
        ) from e
