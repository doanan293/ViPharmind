"""EmailSender adapters: Resend (production) and log (local runs and tests)."""

import logging
from typing import override

import httpx

from pharma_agent.domain.account.ports import DeliveryError, EmailSender

logger = logging.getLogger(__name__)
RESEND_URL = "https://api.resend.com/emails"
# Resend answers this status or above when it does not take the message.
FIRST_ERROR_STATUS = 400


class LogEmailSender(EmailSender):
    """EmailSender that only logs the message: local runs and tests."""

    @override
    async def send(self, *, to: str, subject: str, text: str, html: str) -> None:
        """Log the recipient, subject and text instead of sending."""
        logger.warning(
            "email provider is 'log'; not sent to %s: %s | %s", to, subject, text
        )


class ResendEmailSender:
    """EmailSender over the Resend HTTP API."""

    def __init__(self, *, api_key: str, sender: str, client: httpx.AsyncClient) -> None:
        """Send as `sender` with `api_key` through `client`, which the caller closes.

        The request timeout is the client's.
        """
        self._api_key = api_key
        self._sender = sender
        self._client = client

    async def send(self, *, to: str, subject: str, text: str, html: str) -> None:
        """Send one email through Resend.

        Raises:
            DeliveryError: When the request fails or Resend answers HTTP 400 or above.
        """
        payload = {
            "from": self._sender,
            "to": [to],
            "subject": subject,
            "text": text,
            "html": html,
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            response = await self._client.post(
                RESEND_URL, json=payload, headers=headers
            )
        except httpx.HTTPError as exc:
            raise DeliveryError(f"Resend request failed: {exc}") from exc
        if response.status_code >= FIRST_ERROR_STATUS:
            raise DeliveryError(f"Resend returned HTTP {response.status_code}")
