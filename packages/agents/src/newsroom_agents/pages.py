"""Fetches web pages whose URLs came from search results (ADR 0014).

Those URLs are untrusted, so only public hosts are fetched: a host that resolves to a private,
loopback, link-local or otherwise non-global address is refused, and every redirect is checked
the same way. Pages are capped in size and must be text. A name could still resolve differently
between the check and the connection (DNS rebinding); the newsroom runs on the user's own
machine, so the check keeps search results from reaching its local network in the usual case.
"""

import ipaddress
import socket
import urllib.parse
import urllib.request
from email.message import Message
from typing import IO, Any

MAX_PAGE_BYTES = 2 * 1024 * 1024
USER_AGENT = "newsroom/0.0 (+https://github.com/KernelMcgregor/OpenNewsroom)"


class PageError(RuntimeError):
    pass


def check_public(host: str) -> None:
    """Refuse a host unless every address it resolves to is public."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise PageError(f"{host}: can't resolve ({type(exc).__name__})") from exc
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not address.is_global:
            raise PageError(f"{host}: not a public address")


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PageError("only http(s) pages are fetched")
    check_public(parts.hostname)


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes] | None,
        code: int,
        msg: str,
        headers: Message | dict[str, Any],
        newurl: str,
    ) -> urllib.request.Request | None:
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)  # type: ignore[arg-type]


class PublicPageFetcher:
    def __init__(self, timeout: float = 15.0) -> None:
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_GuardedRedirects())

    def fetch(self, url: str) -> bytes:
        _check_url(url)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with self._opener.open(request, timeout=self._timeout) as response:
            kind = response.headers.get_content_type()
            if not kind.startswith("text/") and kind != "application/xhtml+xml":
                raise PageError(f"not a text page ({kind})")
            body: bytes = response.read(MAX_PAGE_BYTES + 1)
        if len(body) > MAX_PAGE_BYTES:
            raise PageError(f"page is larger than {MAX_PAGE_BYTES} bytes")
        return body
