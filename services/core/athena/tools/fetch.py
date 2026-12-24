"""SSRF-safe HTTP fetch for anything a user, a crawl or a model points us at (ADR-0023).

Every hop is checked before we connect: http(s) only, no credentials in the URL, an allowed port,
and every address the name resolves to must be public. We then connect to the address we checked
(the IP is pinned, so a second DNS answer cannot redirect us: anti-rebinding), sending the original
host name as the Host header and as the TLS server name, so certificates are still verified against
the name. Redirects are followed by hand, at most five, each one re-checked. Bodies are capped.

What comes back is untrusted web content: it goes into prompts only as quoted data (athena.llm).
"""

from __future__ import annotations

import ipaddress
import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

USER_AGENT = "AthenaBot/0.1 (agency content tool)"
ALLOWED_PORTS = frozenset({80, 443, 8080, 8443})
MAX_REDIRECTS = 5

# Ranges that are not on the public internet, beyond what ipaddress flags as private/reserved.
_EXTRA_BLOCKED = [
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "100.64.0.0/10",  # carrier-grade NAT, also App Platform's internal range
        "192.0.0.0/24",
        "198.18.0.0/15",
        "64:ff9b::/96",  # NAT64 can reach IPv4 private space
        "2001:db8::/32",
    )
]

Resolver = Callable[[str, int], list[str]]


class FetchBlocked(Exception):
    """The request was refused before connecting (unsafe scheme, port, address or redirect)."""


class FetchFailed(Exception):
    """The request was allowed but did not succeed (timeout, too large, connection error)."""


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchFailed(f"cannot resolve {host}") from exc
    return sorted({str(info[4][0]) for info in infos})


def is_public_address(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local or ip.is_loopback:
        return False
    return not any(ip in net for net in _EXTRA_BLOCKED)


@dataclass(frozen=True)
class Target:
    url: str
    scheme: str
    host: str
    port: int
    address: str  # the checked IP we will connect to


def check_url(url: str, resolver: Resolver = system_resolver) -> Target:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise FetchBlocked(f"scheme {scheme or '(none)'!r} is not allowed")
    if parts.username or parts.password:
        raise FetchBlocked("credentials in the URL are not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise FetchBlocked("the URL has no host")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise FetchBlocked("the URL has an invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise FetchBlocked(f"port {port} is not allowed")
    try:  # a literal address (including forms like 2130706433 or 0x7f.1, which the resolver expands)
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        if host == "localhost" or host.endswith((".localhost", ".internal", ".local")):
            raise FetchBlocked(f"host {host!r} is not public") from None
        addresses = resolver(host, port)
    if not addresses:
        raise FetchFailed(f"{host} has no addresses")
    bad = [a for a in addresses if not is_public_address(a)]
    if bad:
        raise FetchBlocked(f"{host} resolves to a non-public address ({bad[0]})")
    return Target(url=url, scheme=scheme, host=host, port=port, address=addresses[0])


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status: int
    content_type: str
    content: bytes
    redirects: list[str] = field(default_factory=list[str])

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


@dataclass
class SafeFetcher:
    resolver: Resolver = system_resolver
    max_bytes: int = 5_000_000
    timeout_s: float = 20.0
    transport: httpx.BaseTransport | None = None  # tests inject a MockTransport
    # ADR-0023/0052: the backend's filtering egress proxy. When set, requests go through it by host
    # name and the proxy pins the address it checked; these checks stay as the first wall.
    proxy: str | None = field(default_factory=lambda: os.environ.get("ATHENA_EGRESS_PROXY") or None)

    def get(self, url: str) -> FetchResult:
        deadline = time.monotonic() + self.timeout_s
        redirects: list[str] = []
        current = url
        via = self.proxy if self.transport is None else None
        with httpx.Client(
            transport=self.transport, proxy=via, follow_redirects=False, trust_env=False
        ) as client:
            for _hop in range(MAX_REDIRECTS + 1):
                target = check_url(current, self.resolver)
                response_status, location, content_type, body = self._send(
                    client, target, deadline, proxied=via is not None
                )
                if response_status in (301, 302, 303, 307, 308) and location:
                    current = urljoin(current, location)
                    redirects.append(current)
                    continue
                return FetchResult(url, current, response_status, content_type, body, redirects)
        raise FetchBlocked(f"more than {MAX_REDIRECTS} redirects")

    def post(self, url: str, content: bytes, headers: dict[str, str]) -> FetchResult:
        """POST once, with the same checks as ``get`` and no redirects (a webhook that answers 3xx is
        reported as it is). The response body is read up to ``max_bytes`` and is untrusted."""
        deadline = time.monotonic() + self.timeout_s
        via = self.proxy if self.transport is None else None
        with httpx.Client(
            transport=self.transport, proxy=via, follow_redirects=False, trust_env=False
        ) as client:
            target = check_url(url, self.resolver)
            status, _location, content_type, body = self._send(
                client,
                target,
                deadline,
                proxied=via is not None,
                method="POST",
                content=content,
                extra=headers,
            )
            return FetchResult(url, url, status, content_type, body)

    def _send(
        self,
        client: httpx.Client,
        t: Target,
        deadline: float,
        *,
        proxied: bool = False,
        method: str = "GET",
        content: bytes | None = None,
        extra: dict[str, str] | None = None,
    ) -> tuple[int, str | None, str, bytes]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FetchFailed("timed out")
        parts = urlsplit(t.url)
        if proxied:  # by name: the proxy resolves, checks and pins the address itself
            request = client.build_request(
                method,
                parts._replace(fragment="").geturl(),
                content=content,
                headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity", **(extra or {})},
                extensions={"timeout": httpx.Timeout(remaining).as_dict()},
            )
            return self._read(client, request, deadline)
        ip_host = f"[{t.address}]" if ":" in t.address else t.address
        default_port = 443 if t.scheme == "https" else 80
        netloc = ip_host if t.port == default_port else f"{ip_host}:{t.port}"
        pinned = parts._replace(netloc=netloc, fragment="").geturl()
        host_header = t.host if t.port == default_port else f"{t.host}:{t.port}"
        request = client.build_request(
            method,
            pinned,
            content=content,
            headers={
                "Host": host_header,
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "identity",
                **(extra or {}),
            },
            extensions={"sni_hostname": t.host, "timeout": httpx.Timeout(remaining).as_dict()},
        )
        return self._read(client, request, deadline)

    def _read(
        self, client: httpx.Client, request: httpx.Request, deadline: float
    ) -> tuple[int, str | None, str, bytes]:
        try:
            response = client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            raise FetchFailed("timed out") from exc
        except httpx.HTTPError as exc:
            raise FetchFailed(f"request failed: {type(exc).__name__}") from exc
        try:
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > self.max_bytes:
                raise FetchFailed(f"response larger than {self.max_bytes} bytes")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():  # decoded bytes, so a compression bomb hits the cap too
                size += len(chunk)
                if size > self.max_bytes:
                    raise FetchFailed(f"response larger than {self.max_bytes} bytes")
                if time.monotonic() > deadline:
                    raise FetchFailed("timed out")
                chunks.append(chunk)
            return (
                response.status_code,
                response.headers.get("location"),
                response.headers.get("content-type", ""),
                b"".join(chunks),
            )
        finally:
            response.close()
