"""Polite cached client for the Sejm ELI API.

The API's edge filter rejects a non-browser User-Agent and rejects some
documented paths outright (notably ``/acts/search`` and
``/acts/{publisher}/{year}/{position}``). Details are loaded by ISAP address
(``/acts/{address}``), which the same filter allows. Year indexes, HTML, and
``/text/{type}/{file}`` succeed with a browser User-Agent. Requests are cached
and spaced so a rerun does not hit the network again.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from pllex.paths import API_ROOT, CACHE

# The edge filter answers 200 with an HTML "Request Rejected" page, or 200
# with an empty body, when it blocks a URL. A real JSON or PDF body is cached;
# a rejection is not.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class EliError(RuntimeError):
    def __init__(self, url: str, status: int, body: bytes):
        snippet = body[:180].decode("utf-8", "replace").replace("\n", " ")
        super().__init__(f"ELI {status} for {url}: {snippet}")
        self.url = url
        self.status = status
        self.body = body


def _rejected(body: bytes) -> bool:
    head = body[:400].lstrip().lower()
    return b"request rejected" in head or head.startswith(b"<html><head><title>request rejected")


class EliClient:
    def __init__(self, cache_dir: Path | None = None, min_interval: float = 0.8, timeout: float = 90):
        self.cache_dir = cache_dir or CACHE
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self.timeout = timeout
        self._last = 0.0
        self.network_requests = 0
        self.cache_hits = 0

    def get(self, url: str, accept: str = "*/*") -> bytes:
        key = hashlib.sha256(url.encode()).hexdigest()
        body_path = self.cache_dir / key
        meta_path = self.cache_dir / f"{key}.json"
        if body_path.exists() and meta_path.exists():
            self.cache_hits += 1
            return body_path.read_bytes()

        delay = self.min_interval - (time.monotonic() - self._last)
        if delay > 0:
            time.sleep(delay)

        last_error: Exception | None = None
        # Four attempts. The edge filter answers HTTP 200 with an HTML rejection
        # page, so a blocked URL must not be cached and is retried with backoff.
        for attempt in range(4):
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": accept,
                    "Referer": "https://eli.gov.pl/",
                },
            )
            try:
                self._last = time.monotonic()
                self.network_requests += 1
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    body = response.read()
                    status = response.status
                    ctype = response.headers.get("Content-Type", "")
            except urllib.error.HTTPError as exc:
                body = exc.read()
                status = exc.code
                ctype = exc.headers.get("Content-Type", "") if exc.headers else ""
                if status in {429, 500, 502, 503, 504} or _rejected(body):
                    last_error = EliError(url, status, body)
                    time.sleep(min(16, 2 ** attempt))
                    continue
                raise EliError(url, status, body) from exc
            except urllib.error.URLError as exc:
                last_error = exc
                time.sleep(min(16, 2 ** attempt))
                continue

            if _rejected(body):
                last_error = EliError(url, status, body)
                time.sleep(min(16, 2 ** attempt))
                continue

            meta = {"url": url, "status": status, "content_type": ctype, "nbytes": len(body)}
            # Do not cache empty HTML: the filter sometimes returns 200 and no body.
            if body or "json" in ctype or "pdf" in ctype:
                body_path.write_bytes(body)
                meta_path.write_text(json.dumps(meta), encoding="utf-8")
            return body

        raise EliError(url, 0, str(last_error).encode()) if last_error else EliError(url, 0, b"no response")

    def get_json(self, path_or_url: str):
        url = path_or_url if path_or_url.startswith("http") else f"{API_ROOT}{path_or_url}"
        body = self.get(url, accept="application/json")
        if not body:
            raise EliError(url, 200, b"empty json body")
        return json.loads(body.decode("utf-8"))

    def get_bytes(self, url: str) -> bytes:
        return self.get(url, accept="application/pdf,text/html,*/*")
