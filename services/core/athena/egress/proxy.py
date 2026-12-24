"""A small filtering forward proxy for untrusted fetches (ADR-0023; in the backend container, ADR-0052).

SafeFetcher already checks every hop. The proxy is the second, independent wall: whatever reaches
it, it connects only to public addresses on the allowed ports, resolves the name once and pins the
address it checked (so DNS rebinding between a check and the connection cannot redirect it), and
spaces out requests per domain. It speaks just enough HTTP for a client proxy setting:

- ``CONNECT host:port``: an opaque tunnel (https). TLS is verified end to end by the client.
- ``GET http://host/path``: absolute-form plain http, forwarded with ``Connection: close``.

It listens on loopback only. Run it with ``python -m athena.egress.proxy``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from athena.tools.fetch import (
    ALLOWED_PORTS,
    FetchBlocked,
    FetchFailed,
    Resolver,
    is_public_address,
    system_resolver,
)

log = logging.getLogger("athena.egress")
MAX_HEADER_BYTES = 16_384
Opener = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


async def _open(address: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.wait_for(asyncio.open_connection(address, port), timeout=10)


def pinned_address(host: str, port: int, resolver: Resolver = system_resolver) -> str:
    """The one public address to connect to, or FetchBlocked/FetchFailed."""
    host = host.strip("[]").rstrip(".").lower()
    if port not in ALLOWED_PORTS:
        raise FetchBlocked(f"port {port} is not allowed")
    if not host or host == "localhost" or host.endswith((".localhost", ".internal", ".local")):
        raise FetchBlocked(f"host {host!r} is not public")
    try:
        import ipaddress

        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        addresses = resolver(host, port)
    if not addresses:
        raise FetchFailed(f"{host} has no addresses")
    bad = [a for a in addresses if not is_public_address(a)]
    if bad:
        raise FetchBlocked(f"{host} resolves to a non-public address ({bad[0]})")
    return addresses[0]


@dataclass
class EgressProxy:
    resolver: Resolver = system_resolver
    opener: Opener = _open
    min_interval_s: float = 0.5  # per domain
    _last: dict[str, float] = field(default_factory=dict[str, float])
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def _pace(self, host: str) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._last.get(host, 0.0) + self.min_interval_s - now
            self._last[host] = max(now, self._last.get(host, 0.0) + self.min_interval_s)
        if wait > 0:
            await asyncio.sleep(wait)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            writer.close()
            return
        if len(head) > MAX_HEADER_BYTES:
            await self._refuse(writer, 431, "headers too large")
            return
        request_line, *header_lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = request_line.split(" ", 2)
        except ValueError:
            await self._refuse(writer, 400, "bad request line")
            return
        try:
            if method.upper() == "CONNECT":
                host, _, port_s = target.rpartition(":")
                host, port = host, int(port_s)
                address = pinned_address(host, port, self.resolver)
                await self._pace(host)
                up_reader, up_writer = await self.opener(address, port)
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await writer.drain()
                log.info("egress tunnel", extra={"host": host, "port": port})
                await self._pipe(reader, writer, up_reader, up_writer)
                return
            parts = urlsplit(target)
            if parts.scheme.lower() != "http" or not parts.hostname:
                await self._refuse(writer, 400, "only CONNECT and absolute http:// requests")
                return
            port = parts.port or 80
            address = pinned_address(parts.hostname, port, self.resolver)
            await self._pace(parts.hostname)
            up_reader, up_writer = await self.opener(address, port)
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            kept = [
                h
                for h in header_lines
                if h and not h.lower().startswith(("proxy-", "connection:", "keep-alive:"))
            ]
            up_writer.write(
                (
                    f"{method} {path} {version}\r\n" + "\r\n".join([*kept, "Connection: close"]) + "\r\n\r\n"
                ).encode("latin-1")
            )
            await up_writer.drain()
            log.info("egress request", extra={"host": parts.hostname, "port": port})
            await self._pipe(reader, writer, up_reader, up_writer)
        except FetchBlocked as exc:
            log.warning("egress blocked", extra={"reason": str(exc)})
            await self._refuse(writer, 403, str(exc))
        except (FetchFailed, OSError, TimeoutError, ValueError) as exc:
            await self._refuse(writer, 502, f"cannot reach the target: {type(exc).__name__}")

    async def _refuse(self, writer: asyncio.StreamWriter, code: int, why: str) -> None:
        body = why.encode()
        writer.write(
            f"HTTP/1.1 {code} Refused\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n".encode()
            + body
        )
        with contextlib.suppress(OSError):
            await writer.drain()
        writer.close()

    async def _pipe(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        up_reader: asyncio.StreamReader,
        up_writer: asyncio.StreamWriter,
    ) -> None:
        async def copy(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            try:
                while chunk := await src.read(65_536):
                    dst.write(chunk)
                    await dst.drain()
            except OSError:
                pass
            finally:
                with contextlib.suppress(OSError):
                    dst.close()

        await asyncio.gather(copy(reader, up_writer), copy(up_reader, writer))


async def serve(host: str = "127.0.0.1", port: int = 8899) -> None:
    proxy = EgressProxy()
    server = await asyncio.start_server(proxy.handle, host, port, limit=MAX_HEADER_BYTES * 2)
    log.info("egress proxy listening", extra={"port": port})
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(port=int(os.environ.get("ATHENA_EGRESS_PORT", "8899"))))
