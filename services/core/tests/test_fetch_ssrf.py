"""SSRF suite for the safe fetch (ADR-0023): private and metadata addresses, odd address forms,
DNS rebinding, redirect chains, schemes, ports, credentials and size limits."""

import httpx
import pytest

from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher, check_url, is_public_address

PUBLIC = "93.184.216.34"
DNS = {
    "public.example": [PUBLIC],
    "other.example": ["93.184.216.35"],
    "evil.example": ["10.0.0.7"],
    "mixed.example": [PUBLIC, "127.0.0.1"],  # one bad answer is enough to refuse
    "metadata.example": ["169.254.169.254"],
    "v6private.example": ["fd00::1"],
}


def fake_dns(host: str, _port: int) -> list[str]:
    return DNS.get(host, [])


@pytest.mark.parametrize(
    "addr",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.100.1.1",
        "0.0.0.0", "198.18.0.1", "224.0.0.1", "255.255.255.255", "::1", "fd00::1", "fe80::1",
        "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::a00:1", "::",
    ],
)  # fmt: skip
def test_non_public_addresses_are_refused(addr: str) -> None:
    assert not is_public_address(addr)


@pytest.mark.parametrize("addr", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(addr: str) -> None:
    assert is_public_address(addr)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest/meta-data/",
        "http://2130706433/", "http://0x7f.1/", "http://0177.0.0.1/", "http://localhost/",
        "http://api.localhost/", "http://db.internal/", "http://evil.example/", "http://mixed.example/",
        "http://metadata.example/", "http://v6private.example/", "http://[::ffff:7f00:1]/",
        "file:///etc/passwd", "gopher://public.example/", "ftp://public.example/", "javascript:alert(1)",
        "http://user:pw@public.example/", "http://public.example:22/", "http://public.example:6379/",
        "//public.example/", "http:///nohost",
    ],
)  # fmt: skip
def test_unsafe_urls_are_blocked_before_connecting(url: str) -> None:
    def resolver(host: str, port: int) -> list[str]:
        if host in DNS:
            return DNS[host]
        import socket

        return sorted({str(i[4][0]) for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})

    with pytest.raises(FetchBlocked):
        check_url(url, resolver)


def _fetcher(handler: httpx.MockTransport, resolver=fake_dns, **kw: object) -> SafeFetcher:  # type: ignore[no-untyped-def]
    return SafeFetcher(resolver=resolver, transport=handler, **kw)  # type: ignore[arg-type]


def test_connects_to_the_checked_ip_with_the_original_host_name() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<h1>hi</h1>")

    result = _fetcher(httpx.MockTransport(handler)).get("https://public.example/about?x=1#top")
    assert result.status == 200 and result.text == "<h1>hi</h1>"
    [req] = seen
    assert req.url.host == PUBLIC and req.url.path == "/about" and req.url.query == b"x=1"
    assert req.headers["host"] == "public.example"
    assert req.extensions["sni_hostname"] == "public.example"
    assert "AthenaBot" in req.headers["user-agent"]


def test_dns_rebinding_cannot_change_the_address_after_the_check() -> None:
    answers = iter([[PUBLIC], ["127.0.0.1"]])  # a rebinding server answers differently the second time
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, content=b"ok")

    _fetcher(httpx.MockTransport(handler), resolver=lambda h, p: next(answers)).get("http://rebind.example/")
    assert hosts == [PUBLIC]  # we connected to the address we checked, and asked DNS once


@pytest.mark.parametrize(
    "location",
    [
        "http://evil.example/",
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8080/",
        "file:///etc/passwd",
    ],
)
def test_redirects_into_private_space_are_blocked(location: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": location})

    with pytest.raises(FetchBlocked):
        _fetcher(httpx.MockTransport(handler)).get("http://public.example/")


def test_safe_redirects_are_followed_and_recorded() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "public.example":
            return httpx.Response(301, headers={"location": "https://other.example/new"})
        return httpx.Response(200, content=b"moved")

    result = _fetcher(httpx.MockTransport(handler)).get("http://public.example/old")
    assert result.final_url == "https://other.example/new" and result.redirects == [
        "https://other.example/new"
    ]
    assert result.text == "moved"


def test_redirect_chains_are_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/again"})

    with pytest.raises(FetchBlocked, match="redirects"):
        _fetcher(httpx.MockTransport(handler)).get("http://public.example/")


def test_large_bodies_are_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 2048)

    with pytest.raises(FetchFailed, match="larger"):
        _fetcher(httpx.MockTransport(handler), max_bytes=1024).get("http://public.example/")


def test_timeouts_are_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(FetchFailed, match="timed out"):
        _fetcher(httpx.MockTransport(handler)).get("http://public.example/")


@pytest.mark.skipif(
    __import__("os").environ.get("ATHENA_NETWORK_TESTS") != "1", reason="needs direct internet (set in CI)"
)
def test_real_https_fetch_verifies_the_certificate_against_the_host_name(real_network: None) -> None:
    """Pinning the IP must not break TLS: the certificate is checked against the original name."""
    result = SafeFetcher().get("https://example.com/")
    assert result.status == 200 and "Example Domain" in result.text
