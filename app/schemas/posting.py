"""Accounting posting schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field


class AccountingPosting(BaseModel):
    """Schema for accounting system posting."""

    model_config = {
        "str_strip_whitespace": True,
        "validate_assignment": True,
        "extra": "forbid",
    }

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


class AccountingResponse(BaseModel):
    """Schema for accounting API response."""

    model_config = {"extra": "forbid"}

    success: Annotated[bool, Field(description="Успешность операции")]
    posting_id: Annotated[str | None, Field(None, description="ID проводки")]
    message: Annotated[str, Field(description="Сообщение")]
    errors: Annotated[list[str] | None, Field(None, description="Ошибки")]
