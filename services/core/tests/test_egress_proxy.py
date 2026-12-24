"""The egress proxy (ADR-0023, ADR-0052): public addresses on allowed ports only, pinned, paced."""

from __future__ import annotations

import asyncio
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from athena.egress.proxy import EgressProxy, pinned_address
from athena.tools.fetch import FetchBlocked, SafeFetcher

PUBLIC = "93.184.216.34"


def resolver(host: str, port: int) -> list[str]:
    return {"example.test": [PUBLIC], "rebind.test": [PUBLIC, "10.0.0.5"], "meta.test": ["169.254.169.254"]}[
        host
    ]


def test_only_public_addresses_on_allowed_ports() -> None:
    assert pinned_address("example.test", 443, resolver) == PUBLIC
    for host, port in [
        ("127.0.0.1", 80),
        ("localhost", 443),
        ("meta.test", 80),  # the cloud metadata address
        ("rebind.test", 443),  # one private answer is enough to refuse
        ("example.test", 22),
        ("[::1]", 443),
    ]:
        with pytest.raises(FetchBlocked):
            pinned_address(host, port, resolver)


class _Origin(BaseHTTPRequestHandler):
    seen: list[tuple[str, str]] = []

    def do_GET(self) -> None:  # noqa: N802
        _Origin.seen.append((self.path, self.headers.get("Connection", "")))
        body = b"hello from origin"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        return


@pytest.fixture
def running() -> Iterator[tuple[int, list[tuple[str, int]]]]:
    """The proxy on a free local port; its outbound connections go to a local origin server."""
    origin = HTTPServer(("127.0.0.1", 0), _Origin)
    threading.Thread(target=origin.serve_forever, daemon=True).start()
    dialled: list[tuple[str, int]] = []

    async def opener(address: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialled.append((address, port))  # what the proxy chose: the pinned public address
        return await asyncio.open_connection("127.0.0.1", origin.server_address[1])

    loop = asyncio.new_event_loop()
    proxy = EgressProxy(resolver=resolver, opener=opener, min_interval_s=0)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = loop.run_until_complete(asyncio.start_server(proxy.handle, "127.0.0.1", port))
    threading.Thread(target=loop.run_forever, daemon=True).start()
    yield port, dialled
    loop.call_soon_threadsafe(server.close)
    loop.call_soon_threadsafe(loop.stop)
    origin.shutdown()


def _raw(port: int, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(request)
        return s.recv(4096)


def test_the_proxy_refuses_private_targets_and_odd_ports(running: tuple[int, list[tuple[str, int]]]) -> None:
    port, dialled = running
    assert _raw(port, b"CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 403")
    assert _raw(port, b"CONNECT meta.test:80 HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 403")
    assert _raw(port, b"CONNECT example.test:22 HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 403")
    assert _raw(port, b"GET /relative HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 400")
    assert dialled == []  # nothing was connected for any of these


def test_safe_fetcher_goes_through_the_proxy(running: tuple[int, list[tuple[str, int]]]) -> None:
    port, dialled = running
    _Origin.seen.clear()
    fetcher = SafeFetcher(resolver=resolver, proxy=f"http://127.0.0.1:{port}")
    got = fetcher.get("http://example.test/hello?x=1")
    assert got.status == 200 and got.content == b"hello from origin"
    assert dialled == [(PUBLIC, 80)]  # the proxy connected to the address it checked
    assert _Origin.seen == [("/hello?x=1", "close")]  # origin-form path, one request per connection
    with pytest.raises(FetchBlocked):  # the fetcher's own checks still run first
        SafeFetcher(resolver=resolver, proxy=f"http://127.0.0.1:{port}").get("http://meta.test/")


def test_an_allowed_tunnel_carries_bytes_both_ways(running: tuple[int, list[tuple[str, int]]]) -> None:
    port, dialled = running
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n\r\n")
        assert s.recv(4096).startswith(b"HTTP/1.1 200")
        s.sendall(b"GET /through HTTP/1.1\r\nHost: example.test\r\nConnection: close\r\n\r\n")
        reply = b""
        while chunk := s.recv(4096):
            reply += chunk
    assert reply.startswith(b"HTTP/1.0 200") and reply.endswith(b"hello from origin")
    assert dialled == [(PUBLIC, 443)]
