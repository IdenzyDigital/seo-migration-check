"""HTTP fetching without automatic redirects, so every hop can be inspected."""
from __future__ import annotations

import base64
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

USER_AGENT = (f"Mozilla/5.0 (compatible; seo-migration-check/{__version__}; "
              "+https://github.com/IdenzyDigital/seo-migration-check)")


@dataclass
class Response:
    status: int
    headers: dict
    body: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - urllib hook
        return None


class Fetcher:
    """Thin urllib wrapper: no redirect following, optional Basic auth, retries on 5xx and network errors."""

    def __init__(self, auth: str | None = None, insecure: bool = False, timeout: float = 30,
                 retries: int = 2, user_agent: str = USER_AGENT):
        ctx = ssl.create_default_context()
        if insecure:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        self.opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx))
        headers = [("User-Agent", user_agent), ("Accept-Language", "en")]
        if auth:
            headers.append(("Authorization", "Basic " + base64.b64encode(auth.encode()).decode()))
        self.opener.addheaders = headers
        self.timeout = timeout
        self.retries = retries

    def get(self, url: str) -> Response:
        for attempt in range(self.retries + 1):
            try:
                with self.opener.open(url, timeout=self.timeout) as r:
                    return Response(r.status, _lower(r.headers), _decode(r.read()))
            except urllib.error.HTTPError as e:
                if e.code >= 500 and attempt < self.retries:
                    time.sleep(2)
                    continue
                return Response(e.code, _lower(e.headers), _decode(e.read()))
            except Exception:
                if attempt == self.retries:
                    raise
                time.sleep(1)
        raise RuntimeError("unreachable")


def _lower(headers) -> dict:
    return {k.lower(): v for k, v in dict(headers or {}).items()}


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")
