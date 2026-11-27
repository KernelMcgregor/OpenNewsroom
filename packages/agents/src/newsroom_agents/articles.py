"""Reading a feed item's full article (ADR 0025). A feed carries a headline and a teaser; the
facts and quotes a story needs are on the article's page.

The link comes from the feed, which is scraped content, so the reader is strict about where it
goes: only pages on the feed's own site, only public addresses (checked for every connection,
and the connection is made to the address that was checked, so a name can't switch to a private
one in between), redirects only within the same site, no proxies, http(s) only, web ports
only, HTML only, a size cap and a total time limit (enforced from a timer, so a server that
trickles bytes is cut off too; DNS lookups are bounded by the system resolver's own timeout). It
reads and returns text: it never posts, writes or runs anything. What it returns is untrusted
data like the rest of the evidence.
"""

import codecs
import contextlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import urllib.parse
from html.parser import HTMLParser

from newsroom_agents.scout import USER_AGENT

MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_ARTICLE_CHARS = 20_000
MAX_REDIRECTS = 3
_HTML = ("text/html", "application/xhtml+xml")
# Two-label endings sold as if they were top-level domains (bbc.co.uk, abc.net.au): the site is
# one label more. Without a public-suffix list this is a heuristic, and errs toward "different".
_SECOND_LEVEL = frozenset({"co", "com", "net", "org", "gov", "ac", "edu", "ne", "or", "go"})


class ArticleError(RuntimeError):
    pass


def site(host: str) -> str:
    """The site a host belongs to: example.com for www.example.com or feeds.example.com. An IP
    address is its own site."""
    host = host.casefold().rstrip(".")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    labels = host.split(".")
    keep = 3 if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2 else 2
    return ".".join(labels[-keep:])


def same_site(url: str, feed_url: str) -> bool:
    """Whether `url` is an http(s) page on the same site as the feed, on a web port."""
    parts, feed = urllib.parse.urlsplit(url), urllib.parse.urlsplit(feed_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or not feed.hostname:
        return False
    if parts.username or parts.password:  # user@host tricks readers about where a link goes
        return False
    try:
        port, feed_port = parts.port, feed.port
    except ValueError:  # a port out of range
        return False
    if port not in (None, 80, 443, feed_port):  # no probing other services on the site
        return False
    return site(parts.hostname) == site(feed.hostname)


_V6_GLOBAL = ipaddress.ip_network("2000::/3")
# IPv6 ranges that carry an IPv4 address in their last 32 bits: judged as that address.
_V6_EMBEDDING = tuple(map(ipaddress.ip_network, ("64:ff9b::/96", "64:ff9b:1::/48", "::/96")))


def _public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return _public(address.ipv4_mapped)
        if any(address in net for net in _V6_EMBEDDING):
            return _public(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if address not in _V6_GLOBAL:
            return False
    return address.is_global and not address.is_multicast


def check_public(host: str, port: int = 443) -> str:
    """The address to connect to for `host`, if every address it resolves to is public."""
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ArticleError(f"{host} could not be resolved") from exc
        addresses = [ipaddress.ip_address(str(f[4][0]).split("%")[0]) for f in found]
    if not addresses or not all(_public(a) for a in addresses):
        raise ArticleError(f"{host} is not a public address")
    return str(addresses[0])


def next_url(current: str, location: str, feed_url: str) -> str:
    """Where a redirect goes, if it stays on the feed's site and doesn't drop https."""
    target = urllib.parse.urljoin(current, location)
    if not same_site(target, feed_url):
        raise ArticleError("the article redirected to another site")
    if urllib.parse.urlsplit(current).scheme == "https" != urllib.parse.urlsplit(target).scheme:
        raise ArticleError("the article redirected from https to http")
    return target


class ArticleReader:
    """Fetches article pages for the scout, one at a time, within the rules above."""

    def __init__(self, timeout: float = 10.0) -> None:
        self._timeout = timeout

    def read(self, url: str, feed_url: str) -> str:
        """The article's text, or ArticleError."""
        if not same_site(url, feed_url):
            raise ArticleError("the link is not on the feed's own site")
        deadline = time.monotonic() + self._timeout
        for _ in range(MAX_REDIRECTS + 1):
            status, location, page = self._get(url, deadline)
            if status in (301, 302, 303, 307, 308) and location:
                url = next_url(url, location, feed_url)
                continue
            if status != 200:
                raise ArticleError(f"the article page returned {status}")
            text = extract_article(page)
            if not text:
                raise ArticleError("no article text on the page")
            return text
        raise ArticleError("too many redirects")

    def _get(self, url: str, deadline: float) -> tuple[int, str | None, str]:
        parts = urllib.parse.urlsplit(url)
        host, https = parts.hostname or "", parts.scheme == "https"
        port = parts.port or (443 if https else 80)  # checked by same_site already
        address = check_public(host, port)
        left = deadline - time.monotonic()
        if left <= 0:
            raise ArticleError("timed out")
        conn = (_PinnedHTTPS if https else _PinnedHTTP)(host, address, port, left)
        # The deadline covers the whole read: a server that sends a byte at a time is cut off
        # when it passes, not just when one read waits too long.
        timer = threading.Timer(left, conn.cut_off)
        timer.daemon = True
        timer.start()
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        try:
            headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                return response.status, response.getheader("Location"), ""
            if response.status != 200:
                return response.status, None, ""
            kind = (response.getheader("Content-Type") or "").split(";")[0].strip().casefold()
            if kind not in _HTML:
                raise ArticleError(f"the article page is {_printable(kind) or 'untyped'}, not HTML")
            body = response.read(MAX_PAGE_BYTES + 1)
            if conn.cut:  # cut off mid-page: what arrived is not the whole article
                raise ArticleError("timed out")
            if len(body) > MAX_PAGE_BYTES:
                raise ArticleError(f"the article page is larger than {MAX_PAGE_BYTES} bytes")
            return 200, None, body.decode(_charset(response.headers.get_content_charset()),
                                          errors="replace")  # fmt: skip
        except (OSError, ValueError, http.client.HTTPException) as exc:
            if conn.cut:
                raise ArticleError("timed out") from exc
            raise ArticleError(f"the article could not be fetched ({type(exc).__name__})") from exc
        finally:
            timer.cancel()
            conn.close()


# Text codecs that interpret their input rather than just decode it: never a page's charset.
_NOT_PAGE_CHARSETS = frozenset({"idna", "punycode", "unicode-escape", "raw-unicode-escape",
                                "utf-7"})  # fmt: skip


def _charset(name: str | None) -> str:
    """A text encoding to decode the page with: the page's own if it's a real one, else UTF-8."""
    try:
        info = codecs.lookup(name or "utf-8")
    except LookupError:
        return "utf-8"
    if not getattr(info, "_is_text_encoding", True) or info.name in _NOT_PAGE_CHARSETS:
        return "utf-8"
    return info.name


def _printable(text: str) -> str:
    return "".join(c for c in text if c.isprintable())[:80]


class _Pinned:
    """Connects to the address that was checked, not whatever the name resolves to now, and
    can be cut off from another thread when the deadline passes."""

    cut = False
    # Our own hold on the socket: http.client hands it to the response and forgets it.
    _raw: socket.socket | None = None

    def cut_off(self) -> None:
        self.cut = True
        sock = self._raw
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


class _PinnedHTTP(_Pinned, http.client.HTTPConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float) -> None:
        http.client.HTTPConnection.__init__(self, host, port, timeout=timeout)
        self._address = address

    def connect(self) -> None:
        if self.cut:
            raise ArticleError("timed out")
        self.sock = self._raw = socket.create_connection((self._address, self.port), self.timeout)
        if self.cut:  # the deadline passed while connecting
            self.cut_off()


class _PinnedHTTPS(_Pinned, http.client.HTTPSConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float) -> None:
        http.client.HTTPSConnection.__init__(
            self, host, port, timeout=timeout, context=ssl.create_default_context()
        )
        self._address = address

    def connect(self) -> None:
        if self.cut:
            raise ArticleError("timed out")
        sock = socket.create_connection((self._address, self.port), self.timeout)
        # The certificate is checked against the site's name, as for any https request.
        self._raw = sock
        if self.cut:
            self.cut_off()
        # Wrapping detaches the plain socket, so the timer must hold the TLS one to cut it off.
        self.sock = self._raw = self._context.wrap_socket(sock, server_hostname=self.host)  # type: ignore[attr-defined]
        if self.cut:
            self.cut_off()


def extract_article(page: str) -> str:
    """The article's own words as paragraphs: the first <article>, else <main>, else <body>,
    without navigation, asides, forms, figures, scripts or anything hidden. Text hidden by a
    stylesheet can't be seen here: only inline hiding is caught."""
    parser = _Article()
    parser.feed(page)
    parser.close()
    parser.flush()
    for region in ("article", "main", "body", "page"):
        paragraphs = parser.regions[region]
        if paragraphs:
            return "\n\n".join(paragraphs)[:MAX_ARTICLE_CHARS].strip()
    return ""


# Inline style properties that hide text: these values for display and visibility, zero for the
# sizes and opacity.
_HIDING_VALUES = {"display": {"none"}, "visibility": {"hidden", "collapse"}}
_ZEROED = frozenset({"font-size", "opacity", "height", "width", "max-height", "max-width"})
_ZERO = re.compile(r"^[+-]?0*\.?0*(px|em|rem|pt|%|vh|vw|ex|ch)?$")
_HIDING_CLASSES = frozenset({"hidden", "sr-only", "visually-hidden", "screen-reader-text",
                             "screen-reader-only", "visuallyhidden", "d-none", "is-hidden",
                             "hide", "invisible", "offscreen"})  # fmt: skip


def _hiding_style(style: str) -> bool:
    for declaration in style.split(";"):
        name, _, value = declaration.partition(":")
        name = name.strip()
        value = " ".join(value.replace("!important", "").split())
        if value in _HIDING_VALUES.get(name, ()):
            return True
        if name in _ZEROED and value and _ZERO.match(value):
            return True
        if name == "clip" and value.replace(" ", "").startswith("rect(0"):
            return True
    return False


def _hidden(attrs: list[tuple[str, str | None]]) -> bool:
    for key, value in attrs:
        value = (value or "").casefold()
        if key == "hidden" or (key == "aria-hidden" and value.strip() == "true"):
            return True
        if key == "style" and _hiding_style(value):
            return True
        if key == "class" and _HIDING_CLASSES & set(value.split()):
            return True
    return False


class _Article(HTMLParser):
    _SKIP = frozenset({"head", "title", "nav", "header", "footer", "aside", "form", "script",
                       "style", "noscript", "template", "figure", "figcaption", "svg", "iframe",
                       "button", "select", "dialog", "object", "textarea", "math", "canvas",
                       "video", "audio", "map"})  # fmt: skip
    _BLOCK = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "div",
                        "section", "br", "tr", "td", "th", "pre", "article", "main", "body", "ul",
                        "ol", "dl", "table", "caption", "hr", "dd", "dt", "summary", "details",
                        "address"})  # fmt: skip
    _VOID = frozenset({"br", "hr", "img", "input", "meta", "link", "source", "wbr", "area",
                       "base", "col", "embed", "track", "param"})  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.regions: dict[str, list[str]] = {r: [] for r in ("article", "main", "body", "page")}
        self._open = {"article": 0, "main": 0, "body": 0}
        self._article_done = False  # only the first <article>: later ones are teasers
        self._skip: list[tuple[str, int]] = []  # [tag, nested same-name opens] for skipped elements
        self._buffers: dict[str, list[str]] = {r: [] for r in self.regions}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip:
            if tag == self._skip[-1][0] and tag not in self._VOID:
                self._skip[-1] = (tag, self._skip[-1][1] + 1)
            return
        if tag in self._SKIP or (tag not in self._VOID and _hidden(attrs)):
            self.flush()
            self._skip.append((tag, 0))
            return
        if tag in self._BLOCK:
            self.flush()
        if tag in self._open and not (tag == "article" and self._article_done):
            self._open[tag] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._skip and tag in self._BLOCK:
            self.flush()

    def handle_endtag(self, tag: str) -> None:
        if self._skip:
            if tag == self._skip[-1][0]:
                if self._skip[-1][1]:
                    self._skip[-1] = (tag, self._skip[-1][1] - 1)
                else:
                    self._skip.pop()
            return
        if tag in self._BLOCK:
            self.flush()
        if self._open.get(tag):
            self._open[tag] -= 1
            if tag == "article" and not self._open[tag]:
                self._article_done = True

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        for region in self._active():
            self._buffers[region].append(data)

    def _active(self) -> list[str]:
        return [r for r, n in self._open.items() if n] + ["page"]

    def flush(self) -> None:
        for region, buffer in self._buffers.items():
            text = " ".join("".join(buffer).split())
            if text:
                self.regions[region].append(text)
            buffer.clear()
