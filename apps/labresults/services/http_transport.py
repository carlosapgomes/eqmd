"""Standard-library HTTP transport for hgproxy (GET only, TLS, no redirects)."""

import http.client
import ssl
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Protocol

from apps.labresults.contracts import HttpResponse, LabTransientError


class HttpTransport(Protocol):
    """Minimal injectable GET transport interface."""

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse: ...


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow HTTP 3xx redirects; surface them as responses instead."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


class UrllibTransport:
    """Stdlib urllib transport with validated TLS and redirects disabled."""

    def _build_opener(self) -> urllib.request.OpenerDirector:
        ssl_context = ssl.create_default_context()
        return urllib.request.build_opener(
            _NoRedirectHandler(),
            urllib.request.HTTPSHandler(context=ssl_context),
        )

    def _open(
        self, request: urllib.request.Request, *, timeout: float
    ) -> http.client.HTTPResponse:
        opener = self._build_opener()
        return opener.open(request, timeout=timeout)  # type: ignore[return-value]

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse:
        request = urllib.request.Request(url, headers=dict(headers), method="GET")
        try:
            with self._open(request, timeout=timeout_seconds) as resp:
                return HttpResponse(
                    status_code=int(resp.status),
                    body=resp.read(),
                    headers=dict(resp.headers.items()),
                )
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
                resp_headers = dict(exc.headers.items()) if exc.headers else {}
                return HttpResponse(
                    status_code=int(exc.code),
                    body=body,
                    headers=resp_headers,
                )
            finally:
                exc.close()
        except TimeoutError as exc:
            raise LabTransientError("timeout") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            raise LabTransientError("transport_error") from exc
