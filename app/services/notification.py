"""Notification service for manual review alerts."""

import asyncio
from typing import Any

import httpx

from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)


class NotificationError(Exception):
    """Notification error."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        """Initialize notification error with message and optional details."""
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotificationService:
    """Service for sending notifications about manual review cases."""

    def __init__(self) -> None:
        """Initialize notification service."""
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "NotificationService":
        """Async context manager entry."""
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout=10.0),
            headers={"User-Agent": f"PayDoc-AI/{settings.app_version}"},
        )
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        """Get HTTP client instance."""
        if self._client is None:
            raise NotificationError("Client not initialized. Use async context manager.")
        return self._client

    async def send_manual_review_notification(
        self,
        document_id: str,
        filename: str,
        fallback_reason: str,
        priority: int,
        estimated_review_time: int,
    ) -> bool:
        """
        Send notification about document requiring manual review.

        Args:
            document_id: Document ID
            filename: Original filename
            fallback_reason: Reason for manual review
            priority: Review priority (1-5)
            estimated_review_time: Estimated review time in minutes

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not settings.notification_enabled:
            logger.info("Notifications disabled, skipping notification")
            return True

        try:
            # Send Slack notification if configured
            slack_success = await self._send_slack_notification(
                document_id=document_id,
                filename=filename,
                fallback_reason=fallback_reason,
                priority=priority,
                estimated_review_time=estimated_review_time,
            )

            # Send email notification (mock implementation)
            email_success = await self._send_email_notification(
                document_id=document_id,
                filename=filename,
                fallback_reason=fallback_reason,
                priority=priority,
                estimated_review_time=estimated_review_time,
            )

            success = slack_success or email_success

            logger.info(
                "Manual review notification sent",
                document_id=document_id,
                slack_success=slack_success,
                email_success=email_success,
                overall_success=success,
            )

            return success

        except Exception as e:
            logger.error(
                "Failed to send manual review notification",
                document_id=document_id,
                error=str(e),
            )
            return False

    async def send_processing_error_notification(
        self,
        document_id: str,
        filename: str,
        error_message: str,
        processing_attempts: int,
    ) -> bool:
        """
        Send notification about document processing error.

        Args:
            document_id: Document ID
            filename: Original filename
            error_message: Error description
            processing_attempts: Number of failed attempts

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not settings.notification_enabled:
            return True

        try:
            slack_success = await self._send_slack_error_notification(
                document_id=document_id,
                filename=filename,
                error_message=error_message,
                processing_attempts=processing_attempts,
            )

            logger.info(
                "Processing error notification sent",
                document_id=document_id,
                slack_success=slack_success,
            )

            return slack_success

        except Exception as e:
            logger.error(
                "Failed to send processing error notification",
                document_id=document_id,
                error=str(e),
            )
            return False

    async def _send_slack_notification(
        self,
        document_id: str,
        filename: str,
        fallback_reason: str,
        priority: int,
        estimated_review_time: int,
    ) -> bool:
        """Send Slack notification via webhook."""
        if not settings.slack_webhook_url:
            logger.debug("Slack webhook URL not configured, skipping Slack notification")
            return True

        try:
            priority_emoji = {1: "🟢", 2: "🟡", 3: "🟠", 4: "🔴", 5: "🚨"}
            emoji = priority_emoji.get(priority, "⚪")

            message = {
                "text": f"{emoji} Документ требует ручной проверки",
                "blocks": [
                    {
                        "type": "header",
                        "text": {
                            "type": "plain_text",
                            "text": f"{emoji} Документ требует ручной проверки"
                        }
                    },
                    {
                        "type": "section",
                        "fields": [
                            {
                                "type": "mrkdwn",
                                "text": f"*Документ:* {filename}"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*ID:* `{document_id}`"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*Причина:* {fallback_reason}"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*Приоритет:* {priority}/5"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*Время обработки:* ~{estimated_review_time} мин"
                            }
                        ]
                    },
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {
                                    "type": "plain_text",
                                    "text": "Открыть документ"
                                },
                                "url": f"{settings.app_name}/documents/{document_id}",
                                "style": "primary"
                            }
                        ]
                    }
                ]
            }

            response = await self.client.post(
                settings.slack_webhook_url,
                json=message,
            )

            if response.status_code == 200:
                logger.info("Slack notification sent successfully", document_id=document_id)
                return True
            else:
                logger.warning(
                    "Slack notification failed",
                    document_id=document_id,
                    status_code=response.status_code,
                    response_text=response.text,
                )
                return False

        except Exception as e:
            logger.error(
                "Slack notification error",
                document_id=document_id,
                error=str(e),
            )
            return False

    async def _send_slack_error_notification(
        self,
        document_id: str,
        filename: str,
        error_message: str,
        processing_attempts: int,
    ) -> bool:
        """Send Slack notification about processing error."""
        if not settings.slack_webhook_url:
            return True

        try:
            message = {
                "text": "🚨 Ошибка обработки документа",
                "blocks": [
                    {
                        "type": "header",
                        "text": {
                            "type": "plain_text",
                            "text": "🚨 Ошибка обработки документа"
                        }
                    },
                    {
                        "type": "section",
                        "fields": [
                            {
                                "type": "mrkdwn",
                                "text": f"*Документ:* {filename}"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*ID:* `{document_id}`"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*Попыток:* {processing_attempts}"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*Ошибка:* {error_message}"
                            }
                        ]
                    }
                ]
            }

            response = await self.client.post(
                settings.slack_webhook_url,
                json=message,
            )

            return response.status_code == 200

        except Exception as e:
            logger.error(
                "Slack error notification failed",
                document_id=document_id,
                error=str(e),
            )
            return False

    async def _send_email_notification(
        self,
        document_id: str,
        filename: str,
        fallback_reason: str,
        priority: int,
        estimated_review_time: int,
    ) -> bool:
        """Send email notification (mock implementation)."""
        # Mock email notification - in real implementation, you would
        # integrate with email service (SendGrid, AWS SES, etc.)

        await asyncio.sleep(0.1)  # Simulate email sending delay

        logger.info(
            "Mock email notification sent",
            document_id=document_id,
            filename=filename,
            fallback_reason=fallback_reason,
            priority=priority,
            estimated_review_time=estimated_review_time,
        )

        return True
