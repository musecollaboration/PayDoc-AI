"""Pydantic schemas for document processing."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, List
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, computed_field


# Type aliases for better type hints
DocumentStatus = Literal[
    "pending", "processing", "success", "failed", "manual_review"
]
FileType = Literal["pdf", "jpg", "jpeg", "png"]


class BaseSchema(BaseModel):
    """Base schema with common configuration."""

    model_config = {
        "str_strip_whitespace": True,
        "validate_assignment": True,
        "use_enum_values": True,
        "extra": "forbid",
    }


class DocumentUpload(BaseSchema):
    """Schema for document upload request."""

    pass  # File will be handled by FastAPI's UploadFile


class ExtractedData(BaseSchema):
    """Schema for extracted payment document data."""

    # Company information
    inn: Annotated[str | None, Field(None, description="ИНН (10 или 12 цифр)")]
    kpp: Annotated[str | None, Field(None, description="КПП (9 цифр)")]
    company_name: Annotated[str | None, Field(None, description="Наименование организации")]

    # Bank information
    bik: Annotated[str | None, Field(None, description="БИК банка (9 цифр)")]
    bank_name: Annotated[str | None, Field(None, description="Наименование банка")]
    account_number: Annotated[str | None, Field(None, description="Расчетный счет (20 цифр)")]

    # Payment information
    amount: Annotated[Decimal | None, Field(None, description="Сумма платежа")]
    currency: Annotated[str, Field(default="RUB", description="Валюта")]
    payment_purpose: Annotated[str | None, Field(None, description="Назначение платежа")]
    payment_date: Annotated[datetime | None, Field(None, description="Дата платежа")]

    # Document information
    document_number: Annotated[str | None, Field(None, description="Номер документа")]
    document_date: Annotated[datetime | None, Field(None, description="Дата документа")]

    @field_validator("inn")
    @classmethod
    def validate_inn(cls, v: str | None) -> str | None:
        """Validate Russian INN (10 or 12 digits)."""
        if v is None:
            return v

        # Remove all non-digits
        inn = re.sub(r'\D', '', v)

        if len(inn) not in (10, 12):
            raise ValueError("ИНН должен содержать 10 или 12 цифр")

        # Validate INN checksum
        if len(inn) == 10:
            if not cls._validate_inn_10(inn):
                raise ValueError("Неверная контрольная сумма ИНН")
        elif len(inn) == 12:
            if not cls._validate_inn_12(inn):
                raise ValueError("Неверная контрольная сумма ИНН")

        return inn

    @field_validator("kpp")
    @classmethod
    def validate_kpp(cls, v: str | None) -> str | None:
        """Validate Russian KPP (9 digits)."""
        if v is None:
            return v

        kpp = re.sub(r'\D', '', v)
        if len(kpp) != 9:
            raise ValueError("КПП должен содержать 9 цифр")

        return kpp

    @field_validator("bik")
    @classmethod
    def validate_bik(cls, v: str | None) -> str | None:
        """Validate Russian BIK (9 digits)."""
        if v is None:
            return v

        bik = re.sub(r'\D', '', v)
        if len(bik) != 9:
            raise ValueError("БИК должен содержать 9 цифр")

        # First two digits should be 04 for Russian banks
        if not bik.startswith('04'):
            raise ValueError("БИК должен начинаться с 04")

        return bik

    @field_validator("account_number")
    @classmethod
    def validate_account_number(cls, v: str | None) -> str | None:
        """Validate Russian bank account number (20 digits)."""
        if v is None:
            return v

        account = re.sub(r'\D', '', v)
        if len(account) != 20:
            raise ValueError("Номер счета должен содержать 20 цифр")

        return account

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: Decimal | None) -> Decimal | None:
        """Validate payment amount."""
        if v is None:
            return v

        if v <= 0:
            raise ValueError("Сумма должна быть больше нуля")

        if v > Decimal('999999999.99'):
            raise ValueError("Сумма слишком большая")

        return v.quantize(Decimal('0.01'))

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Validate currency code."""
        allowed_currencies = {"RUB", "USD", "EUR"}
        if v.upper() not in allowed_currencies:
            raise ValueError(f"Валюта должна быть одной из: {', '.join(allowed_currencies)}")
        return v.upper()

    @staticmethod
    def _validate_inn_10(inn: str) -> bool:
        """Validate 10-digit INN checksum."""
        coefficients = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        checksum = sum(int(inn[i]) * coefficients[i] for i in range(9)) % 11
        if checksum > 9:
            checksum %= 10
        return checksum == int(inn[9])

    @staticmethod
    def _validate_inn_12(inn: str) -> bool:
        """Validate 12-digit INN checksum."""
        coefficients1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        coefficients2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]

        checksum1 = sum(int(inn[i]) * coefficients1[i] for i in range(10)) % 11
        if checksum1 > 9:
            checksum1 %= 10

        checksum2 = sum(int(inn[i]) * coefficients2[i] for i in range(11)) % 11
        if checksum2 > 9:
            checksum2 %= 10

        return checksum1 == int(inn[10]) and checksum2 == int(inn[11])


class ValidationError(BaseModel):
    """Validation error schema."""
    field: str
    message: str
    severity: str  # "error", "warning", "info"


class ValidationResult(BaseModel):
    """Document validation result schema."""
    is_valid: bool
    errors: List[ValidationError]
    confidence_score: float


class DocumentResponse(BaseSchema):
    """Schema for document response."""

    id: Annotated[UUID, Field(description="Уникальный идентификатор документа")]
    filename: Annotated[str, Field(description="Имя файла")]
    status: Annotated[DocumentStatus, Field(description="Статус обработки")]
    file_size: Annotated[int, Field(description="Размер файла в байтах")]
    content_type: Annotated[str, Field(description="MIME тип файла")]

    extracted_data: Annotated[
        ExtractedData | None,
        Field(None, description="Извлеченные данные")
    ]
    validation_errors: Annotated[
        list[ValidationError] | None,
        Field(None, description="Ошибки валидации")
    ]

    processing_attempts: Annotated[int, Field(description="Количество попыток обработки")]
    accounting_posted: Annotated[bool, Field(description="Отправлено в учетную систему")]

    created_at: Annotated[datetime, Field(description="Дата создания")]
    updated_at: Annotated[datetime, Field(description="Дата обновления")]
    processed_at: Annotated[
        datetime | None,
        Field(None, description="Дата завершения обработки")
    ]

    @computed_field
    @property
    def file_size_mb(self) -> float:
        """File size in megabytes."""
        return round(self.file_size / (1024 * 1024), 2)


class DocumentCreate(BaseSchema):
    """Schema for creating a document."""

    filename: Annotated[str, Field(description="Имя файла")]
    file_path: Annotated[str, Field(description="Путь к файлу")]
    file_size: Annotated[int, Field(description="Размер файла")]
    content_type: Annotated[str, Field(description="MIME тип")]
    file_hash: Annotated[str, Field(description="Хеш файла")]


class DocumentUpdate(BaseSchema):
    """Schema for updating a document."""

    status: Annotated[DocumentStatus | None, Field(None, description="Статус")]
    ocr_text: Annotated[str | None, Field(None, description="Текст OCR")]
    extracted_data: Annotated[ExtractedData | None, Field(None, description="Извлеченные данные")]
    validation_errors: Annotated[list[ValidationError] | None, Field(None, description="Ошибки валидации")]
    last_error: Annotated[str | None, Field(None, description="Последняя ошибка")]
    processing_attempts: Annotated[int | None, Field(None, description="Попытки обработки")]
    accounting_posted: Annotated[bool | None, Field(None, description="Отправлено в учетную систему")]
    accounting_response: Annotated[dict[str, Any] | None, Field(None, description="Ответ учетной системы")]
    processed_at: Annotated[datetime | None, Field(None, description="Дата обработки")]


class HealthCheckResponse(BaseSchema):
    """Schema for health check response."""

    status: Annotated[Literal["healthy", "unhealthy"], Field(description="Статус сервиса")]
    version: Annotated[str, Field(description="Версия приложения")]
    timestamp: Annotated[datetime, Field(description="Время проверки")]

    database: Annotated[bool, Field(description="Доступность базы данных")]
    redis: Annotated[bool, Field(description="Доступность Redis")]
    accounting_api: Annotated[bool, Field(description="Доступность API учета")]

    uptime_seconds: Annotated[float, Field(description="Время работы в секундах")]


class AccountingPosting(BaseSchema):
    """Schema for accounting system posting."""

    document_id: Annotated[UUID, Field(description="ID документа")]
    amount: Annotated[Decimal, Field(description="Сумма")]
    currency: Annotated[str, Field(description="Валюта")]
    payment_date: Annotated[datetime, Field(description="Дата платежа")]

    # Accounting details
    debit_account: Annotated[str, Field(description="Дебетовый счет")]
    credit_account: Annotated[str, Field(description="Кредитовый счет")]
    description: Annotated[str, Field(description="Описание операции")]

    # Company information
    company_inn: Annotated[str, Field(description="ИНН организации")]
    company_name: Annotated[str, Field(description="Наименование организации")]
