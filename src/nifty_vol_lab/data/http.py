"""Polite HTTP client: per-host throttling, bounded retries, explicit outcome types."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse

import requests

from nifty_vol_lab.calendars import now_utc
from nifty_vol_lab.config import Settings
from nifty_vol_lab.errors import NotPublishedError, SourceUnavailableError
from nifty_vol_lab.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int
    content: bytes
    content_type: str | None
    last_modified: str | None
    retrieved_at: datetime


class PoliteHttp:
    """``requests`` wrapper that never hammers a host and classifies failures.

    * 404 / 410 → :class:`NotPublishedError` (no file for that date — not retried)
    * 401 / 403 → :class:`SourceUnavailableError` (access refused — not retried)
    * timeouts, connection errors, 429 and 5xx → retried with exponential backoff
    """

    def __init__(self, settings: Settings, session: requests.Session | None = None) -> None:
        rt = settings.runtime
        self.timeout = rt.http_timeout_s
        self.min_interval = rt.http_min_interval_s
        self.max_retries = rt.http_max_retries
        self.session = session or requests.Session()
        self.session.headers.update({
            "User-Agent": rt.user_agent,
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._last_call: dict[str, float] = {}

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        last = self._last_call.get(host)
        if last is not None:
            wait = self.min_interval - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last_call[host] = time.monotonic()

    def get(self, url: str, *, accept: str = "*/*", referer: str | None = None) -> FetchResult:
        headers = {"Accept": accept}
        if referer:
            headers["Referer"] = referer
        attempt = 0
        while True:
            attempt += 1
            self._throttle(url)
            try:
                resp = self.session.get(url, headers=headers, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt > self.max_retries:
                    raise SourceUnavailableError(f"{url}: {exc}") from exc
                backoff = 2 ** (attempt - 1)
                log.warning("http_retry", url=url, attempt=attempt, error=type(exc).__name__)
                time.sleep(backoff)
                continue
            status = resp.status_code
            if status in (404, 410):
                raise NotPublishedError(f"{url}: HTTP {status}")
            if status in (401, 403):
                raise SourceUnavailableError(f"{url}: HTTP {status} (access refused)")
            if status == 429 or status >= 500:
                if attempt > self.max_retries:
                    raise SourceUnavailableError(f"{url}: HTTP {status} after {attempt} attempts")
                time.sleep(2 ** attempt)
                continue
            if status != 200:
                raise SourceUnavailableError(f"{url}: unexpected HTTP {status}")
            return FetchResult(
                url=resp.url,
                status=status,
                content=resp.content,
                content_type=resp.headers.get("Content-Type"),
                last_modified=resp.headers.get("Last-Modified"),
                retrieved_at=now_utc(),
            )
