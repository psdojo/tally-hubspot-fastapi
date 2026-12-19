"""HubSpot CRM Contacts v3 API client with error handling and bounded retries."""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx


class HubSpotError(Exception):
    """Base exception for HubSpot API failures."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class HubSpotAuthError(HubSpotError):
    """Raised when HubSpot authentication or authorization fails (401/403 or missing token)."""


class HubSpotRateLimitError(HubSpotError):
    """Raised when HubSpot rate limits persist after retries (429)."""


class HubSpotTransientError(HubSpotError):
    """Raised when transient 5xx or network errors persist after retries."""


class HubSpotClientError(HubSpotError):
    """Raised for non-retryable 4xx client errors from HubSpot."""


def _parse_retry_after(response: httpx.Response, fallback: float, max_sleep: float = 3.0) -> float:
    raw = response.headers.get("Retry-After")
    if raw:
        try:
            return min(max(float(raw), 0.1), max_sleep)
        except ValueError:
            pass
    return min(fallback, max_sleep)


class HubSpotClient:
    """Async client for HubSpot CRM Contacts v3 upsert operations."""

    def __init__(
        self,
        access_token: str,
        *,
        base_url: str = "https://api.hubapi.com",
        timeout_seconds: float = 4.0,
        max_retries: int = 2,
        retry_base_delay: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not access_token:
            raise HubSpotAuthError("HUBSPOT_ACCESS_TOKEN is not configured")
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay
        self._transport = transport

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers={"Authorization": f"Bearer {self._access_token}"},
            timeout=self._timeout_seconds,
            transport=self._transport,
        )

    async def _request_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        *,
        json: dict[str, Any],
    ) -> httpx.Response:
        attempt = 0
        while True:
            try:
                response = await client.request(method, path, json=json)
            except httpx.RequestError as exc:
                if attempt < self._max_retries:
                    delay = self._retry_base_delay * (2**attempt) + random.uniform(0, 0.2)
                    await asyncio.sleep(delay)
                    attempt += 1
                    continue
                raise HubSpotTransientError(f"HubSpot request failed: {exc}") from exc

            status = response.status_code
            if 200 <= status < 300:
                return response

            if status in (401, 403):
                raise HubSpotAuthError(
                    f"HubSpot authentication failed with status {status}",
                    status_code=status,
                )

            if status == 429:
                if attempt < self._max_retries:
                    backoff = self._retry_base_delay * (2**attempt)
                    delay = _parse_retry_after(response, backoff)
                    await asyncio.sleep(delay)
                    attempt += 1
                    continue
                raise HubSpotRateLimitError(
                    "HubSpot rate limit exceeded after retries",
                    status_code=status,
                )

            if 500 <= status < 600:
                if attempt < self._max_retries:
                    delay = self._retry_base_delay * (2**attempt) + random.uniform(0, 0.2)
                    await asyncio.sleep(delay)
                    attempt += 1
                    continue
                raise HubSpotTransientError(
                    f"HubSpot server error {status} after retries",
                    status_code=status,
                )

            raise HubSpotClientError(
                f"HubSpot rejected request with status {status}",
                status_code=status,
            )

    async def upsert_contact(self, fields: dict[str, str]) -> dict[str, str]:
        """Search for a contact by email, updating if found or creating otherwise."""
        email = fields.get("email")
        if not email:
            raise ValueError("Contact email is required for HubSpot upsert")

        # Never overwrite existing HubSpot data with empty values.
        properties = {key: value for key, value in fields.items() if value}

        async with self._build_client() as client:
            search_response = await self._request_with_retry(
                client,
                "POST",
                "/crm/v3/objects/contacts/search",
                json={
                    "filterGroups": [
                        {
                            "filters": [
                                {
                                    "propertyName": "email",
                                    "operator": "EQ",
                                    "value": email,
                                }
                            ]
                        }
                    ],
                    "properties": ["email"],
                },
            )
            results = search_response.json().get("results", [])

            if results:
                contact_id = str(results[0]["id"])
                await self._request_with_retry(
                    client,
                    "PATCH",
                    f"/crm/v3/objects/contacts/{contact_id}",
                    json={"properties": properties},
                )
                return {"action": "updated", "id": contact_id}

            create_response = await self._request_with_retry(
                client,
                "POST",
                "/crm/v3/objects/contacts",
                json={"properties": properties},
            )
            return {
                "action": "created",
                "id": str(create_response.json()["id"]),
            }
