"""One shared HTTP client: a polite User-Agent, timeouts and a short retry loop."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class Net:
    def __init__(self, user_agent: str, timeout: float = 25.0, retries: int = 2):
        self.retries = retries
        self.client = httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=timeout,
            follow_redirects=True,
        )

    def request(self, method: str, url: str, retries: int | None = None, **kwargs: Any) -> httpx.Response:
        retries = self.retries if retries is None else retries
        delay = 1.5
        for attempt in range(retries + 1):
            try:
                response = self.client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt == retries:
                    raise
                log.debug("retrying %s after %s", url, exc)
            else:
                if response.status_code not in RETRY_STATUS or attempt == retries:
                    response.raise_for_status()
                    return response
                log.debug("retrying %s after HTTP %s", url, response.status_code)
            time.sleep(delay)
            delay *= 2
        raise AssertionError("unreachable")

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def json(self, url: str, **kwargs: Any) -> Any:
        return self.get(url, **kwargs).json()

    def text(self, url: str, **kwargs: Any) -> str:
        return self.get(url, **kwargs).text

    def content(self, url: str, **kwargs: Any) -> bytes:
        return self.get(url, **kwargs).content

    def post_json(self, url: str, payload: Any, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, json=payload, **kwargs)

    def close(self) -> None:
        self.client.close()
