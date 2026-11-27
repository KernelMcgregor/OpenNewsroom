"""Fetching pages whose URLs came from search results: untrusted URLs, so only public hosts,
checked again on every redirect, with a size cap and text content only."""

import socket
from typing import Any

import pytest

from newsroom_agents.pages import PageError, PublicPageFetcher, check_public


@pytest.mark.parametrize(
    "host", ["localhost", "127.0.0.1", "10.1.2.3", "192.168.0.10", "169.254.169.254", "::1",
             "fd00::1", "0.0.0.0"],
)  # fmt: skip
def test_private_and_local_hosts_are_refused(host: str) -> None:
    with pytest.raises(PageError, match="not a public address"):
        check_public(host)


def test_a_name_that_resolves_anywhere_private_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, *args: Any) -> list[Any]:
        return [(socket.AF_INET, 0, 0, "", ("93.184.216.34", 0)),
                (socket.AF_INET, 0, 0, "", ("10.0.0.5", 0))]  # fmt: skip

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(PageError, match="not a public address"):
        check_public("sneaky.example")


def test_only_http_urls_are_fetched() -> None:
    with pytest.raises(PageError, match="http"):
        PublicPageFetcher().fetch("file:///etc/passwd")


def test_a_redirect_to_a_private_address_is_refused() -> None:
    import urllib.request

    from newsroom_agents.pages import _GuardedRedirects

    request = urllib.request.Request("https://news.example/a")
    with pytest.raises(PageError, match="not a public address"):
        _GuardedRedirects().redirect_request(request, None, 302, "Found", {},
                                             "http://169.254.169.254/latest")  # fmt: skip
