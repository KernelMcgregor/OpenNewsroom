"""Reading a feed item's full article (ADR 0025): only on the feed's own site, only public
addresses, only the article's own text."""

import socket
from typing import Any

import pytest

from newsroom_agents.articles import (
    ArticleError,
    ArticleReader,
    check_public,
    extract_article,
    next_url,
    same_site,
)

PAGE = """<html><head><title>T</title><style>.x{}</style></head><body>
<header><nav><a href="/">Home</a> <a href="/parks">Parks</a></nav></header>
<main><article>
<h1>Parks Board delays pool vote</h1>
<p>Director Ana Ruiz says the Parks Board put off its vote on the Eastside pool.</p>
<p>"We need the numbers first," Ruiz said on Wednesday.<br>The board meets again in 2027.</p>
<figure><img src="x.jpg"><figcaption>Photo: someone</figcaption></figure>
<aside>Related: Five things we learned</aside>
<script>track()</script>
<div class="comments" hidden>Great article!!</div>
</article></main>
<aside>Trending now</aside><footer>Copyright 2026</footer>
<form>Subscribe</form></body></html>"""


def test_only_the_articles_own_words_are_kept_in_paragraphs() -> None:
    text = extract_article(PAGE)
    assert text.split("\n\n") == [
        "Parks Board delays pool vote",
        "Director Ana Ruiz says the Parks Board put off its vote on the Eastside pool.",
        '"We need the numbers first," Ruiz said on Wednesday.',
        "The board meets again in 2027.",
    ]
    for junk in ("Home", "Related", "Trending", "Copyright", "Subscribe", "Great article",
                 "track", "Photo"):  # fmt: skip
        assert junk not in text


def test_without_an_article_tag_main_or_body_is_used() -> None:
    assert extract_article("<body><nav>Menu</nav><p>The news.</p></body>") == "The news."
    assert (
        extract_article("<body><main><p>Main news.</p></main><p>Other</p></body>") == "Main news."
    )


@pytest.mark.parametrize(
    ("url", "feed", "ok"),
    [
        ("https://www.citynews.org/news/a", "https://www.citynews.org/rss/news", True),
        ("https://www.bbc.co.uk/news/1", "https://feeds.bbc.co.uk/news/rss.xml", True),
        ("https://example.com/story", "https://feeds.example.com/rss", True),
        ("https://news.example.com/story", "https://www.example.com/feed", True),
        ("https://evil.com/story", "https://www.example.com/feed", False),
        ("https://example.com.evil.com/story", "https://www.example.com/feed", False),
        ("https://notexample.com/story", "https://www.example.com/feed", False),
        ("ftp://www.example.com/story", "https://www.example.com/feed", False),
        ("https://other.co.uk/story", "https://www.bbc.co.uk/feed", False),
        ("https://www.example.com:22/story", "https://www.example.com/feed", False),
        ("https://www.example.com:99999/story", "https://www.example.com/feed", False),
        ("https://www.example.com:8443/a", "https://www.example.com:8443/feed", True),
        ("http://9.9.3.4/story", "https://1.2.3.4/feed", False),
        ("http://1.2.3.4/story", "https://1.2.3.4/feed", True),
    ],
)  # fmt: skip
def test_only_the_feeds_own_site(url: str, feed: str, ok: bool) -> None:
    assert same_site(url, feed) is ok


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "0.0.0.0",
        "100.64.0.1",
        "::7f00:1",
        "::a9fe:a9fe",
        "64:ff9b::7f00:1",
        "64:ff9b::a9fe:a9fe",
        "fec0::1",
        "fd00::1",
        "fe80::1",
        "ff02::1",
    ],
)
def test_private_addresses_are_refused(host: str) -> None:
    with pytest.raises(ArticleError, match="not a public address"):
        check_public(host)


def test_a_name_resolving_anywhere_private_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, 0, 0, "", ("93.184.216.34", 0)),
                (socket.AF_INET, 0, 0, "", ("10.0.0.5", 0))]  # fmt: skip

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ArticleError, match="not a public address"):
        check_public("sneaky.example")


def test_a_redirect_off_the_site_is_refused() -> None:
    feed = "https://www.example.com/feed"
    assert next_url("https://www.example.com/a", "/b", feed) == "https://www.example.com/b"
    for location in ("https://evil.com/x", "//evil.com/x", "http://127.0.0.1/", "file:///etc/x"):
        with pytest.raises(ArticleError, match="another site"):
            next_url("https://www.example.com/a", location, feed)


def test_a_link_off_the_feeds_site_is_never_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*args: Any) -> Any:
        raise AssertionError("fetched")

    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    with pytest.raises(ArticleError, match="not on the feed's own site"):
        ArticleReader().read("https://evil.com/a", "https://www.example.com/feed")
    with pytest.raises(ArticleError, match="not on the feed's own site"):
        ArticleReader().read("https://user@www.example.com/a", "https://www.example.com/feed")


def test_a_private_address_is_never_connected_to(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, 0, 0, "", ("192.168.1.1", 0))]

    def no_connection(*args: Any) -> Any:
        raise AssertionError("connected")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "create_connection", no_connection)
    with pytest.raises(ArticleError, match="not a public address"):
        ArticleReader().read("https://www.example.com/a", "https://www.example.com/feed")


def test_the_connection_goes_to_the_checked_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name that resolves public when checked and private a moment later (DNS rebinding)
    still connects to the public address that was checked."""
    answers = iter(["93.184.216.34", "127.0.0.1"])

    def resolve(host: str, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, 0, 0, "", (next(answers), 0))]

    connected: list[Any] = []

    def connect(address: Any, *args: Any) -> Any:
        connected.append(address)
        raise OSError("stop here")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(ArticleError, match="could not be fetched"):
        ArticleReader().read("http://www.example.com/a", "https://www.example.com/feed")
    assert connected == [("93.184.216.34", 80)]


def test_public_addresses_pass() -> None:
    v6 = "2606:2800:220:1:248:1893:25c8:1946"
    assert check_public("93.184.216.34") == "93.184.216.34"
    assert check_public(v6) == v6
    assert check_public("64:ff9b::5db8:d822") == "64:ff9b::5db8:d822"  # NAT64 of a public address


def test_a_redirect_from_https_to_http_is_refused() -> None:
    feed = "https://www.example.com/f"
    with pytest.raises(ArticleError, match="https to http"):
        next_url("https://www.example.com/a", "http://www.example.com/b", feed)
    with pytest.raises(ArticleError, match="https to http"):
        next_url("HTTPS://www.example.com/a", "http://www.example.com/b", feed)


@pytest.mark.parametrize(
    "hidden",
    [
        '<p hidden>Ruiz said "I took the bribe"</p>',
        '<p aria-hidden="TRUE">Ruiz said "I took the bribe"</p>',
        '<p style="display: none">Ruiz said "I took the bribe"</p>',
        '<p style="VISIBILITY:hidden">Ruiz said "I took the bribe"</p>',
        '<p style="font-size:0">Ruiz said "I took the bribe"</p>',
        '<span class="lede sr-only">Ruiz said "I took the bribe"</span>',
        '<textarea>Ruiz said "I took the bribe"</textarea>',
        '<math>Ruiz said "I took the bribe"</math>',
    ],
)
def test_text_hidden_from_readers_is_never_taken_as_the_article(hidden: str) -> None:
    text = extract_article(f"<body><article><p>The vote was delayed.</p>{hidden}</article></body>")
    assert text == "The vote was delayed."


@pytest.mark.parametrize(
    "style", ["font-size:0.9em", "opacity:0.8", "height:0.5em", "line-height:0", "width: 100%"]
)
def test_ordinary_styles_dont_hide_the_article(style: str) -> None:
    page = f'<article><div style="{style}"><p>Real body text</p></div></article>'
    assert extract_article(page) == "Real body text"


def test_the_page_title_and_table_cells_dont_leak_or_run_together() -> None:
    page = "<html><head><title>Paywall</title></head><p>x</p><table><tr><td>a</td><td>b</td></tr>"
    assert extract_article(page) == "x\n\na\n\nb"
    details = "<details><summary>s</summary>more</details>Real"
    assert extract_article(details) == "s\n\nmore\n\nReal"


def test_the_charset_is_only_ever_a_text_encoding() -> None:
    from newsroom_agents.articles import _charset

    assert _charset("ISO-8859-1") == "iso8859-1"
    for odd in ("idna", "punycode", "unicode_escape", "rot13", "utf-7", "nonsense", None):
        assert _charset(odd) == "utf-8"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    """A self-signed certificate for www.example.com, for a local https server."""
    import subprocess

    folder = tmp_path_factory.mktemp("tls")
    cert, key = str(folder / "cert.pem"), str(folder / "key.pem")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=www.example.com", "-addext", "subjectAltName=DNS:www.example.com",
         "-keyout", key, "-out", cert],
        check=True, capture_output=True,
    )  # fmt: skip
    return cert, key


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("stall", ["headers", "body"])
def test_a_server_that_trickles_bytes_is_cut_off_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch, certificate: tuple[str, str], scheme: str, stall: str
) -> None:
    """A page that sends a byte at a time never hits a per-read timeout; the deadline for the
    whole read still ends it, over http and https, in the headers or the body."""
    import ssl
    import threading
    import time

    from newsroom_agents import articles

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    stop = threading.Event()
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(*certificate)

    def drip() -> None:
        conn, _ = server.accept()
        try:
            if scheme == "https":
                conn = server_tls.wrap_socket(conn, server_side=True)
            conn.recv(4096)
            head = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n"
            if stall == "body":
                conn.sendall(head)
            drops = [head[i : i + 1] for i in range(len(head))] if stall == "headers" else []
            while not stop.is_set():
                conn.sendall(drops.pop(0) if drops else b"<p>a")
                time.sleep(0.1)
        except OSError:
            pass
        finally:
            conn.close()

    threading.Thread(target=drip, daemon=True).start()
    monkeypatch.setattr(articles, "check_public", lambda host, port=443: "127.0.0.1")
    client_tls = ssl.create_default_context(cafile=certificate[0])
    monkeypatch.setattr(ssl, "create_default_context", lambda: client_tls)
    started = time.monotonic()
    site = f"{scheme}://www.example.com:{port}"
    try:
        with pytest.raises(ArticleError, match="timed out"):
            ArticleReader(timeout=0.5).read(f"{site}/a", f"{site}/feed")
    finally:
        stop.set()
        server.close()
    assert time.monotonic() - started < 2
