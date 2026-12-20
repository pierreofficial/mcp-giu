"""The client IP of a request, aware of trusted reverse proxies (T055).

Behind a reverse proxy (in production, the Azure Container Apps ingress) the TCP
peer is the proxy, and the client's address is in `X-Forwarded-For`, which each
proxy appends to. That header is trusted only when the peer is one of
`GIU_TRUSTED_PROXIES` (default: none, so the peer is the client). Then its entries
are read from the right, skipping trusted proxies, and the first other address is
the client: entries left of it came from the client and can be forged.

uvicorn's own forwarded-header handling is turned off (`proxy_headers=False`), so
this is the only place that reads the header.
"""

import ipaddress
from collections.abc import Iterable, Sequence

from starlette.requests import HTTPConnection

from giu_cms_mcp.config import ConfigError

TRUSTED_PROXIES_VARIABLE = "GIU_TRUSTED_PROXIES"
IPV6_PREFIX = 64
UNKNOWN_IP = "unknown"
"""The rate-limit bucket of requests without a client address: they share one limit."""

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def parse_trusted_proxies(value: str | None) -> tuple[Network, ...]:
    """Parse `GIU_TRUSTED_PROXIES`: comma-separated addresses or CIDR networks.

    Empty or unset means no trusted proxy. Raises `ConfigError` on an invalid entry.
    """
    networks: list[Network] = []
    for entry in (value or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            raise ConfigError(
                f"{TRUSTED_PROXIES_VARIABLE} must be comma-separated IP addresses or "
                "CIDR networks, like 10.0.0.0/16,192.168.1.10."
            ) from None
    return tuple(networks)


def _address(value: str) -> Address | None:
    """An address from a peer or an `X-Forwarded-For` entry, which may carry a port."""
    value = value.strip()
    if value.startswith("["):
        # "[2001:db8::1]:443"
        value = value[1:].split("]", 1)[0]
    elif value.count(":") == 1:
        # "203.0.113.7:51234"
        value = value.split(":", 1)[0]
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def ip_bucket(client_ip: str | None) -> str:
    """What per-IP rate limits count by: the address, or its /64 for IPv6.

    An IPv4-mapped IPv6 address counts as its IPv4 address. A missing or unparsable
    address falls in one shared `UNKNOWN_IP` bucket.
    """
    if not client_ip:
        return UNKNOWN_IP
    try:
        address = ipaddress.ip_address(client_ip.strip())
    except ValueError:
        return UNKNOWN_IP
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, IPV6_PREFIX), strict=False))
    return str(address)


class ClientIp:
    """Resolves a request's client IP; trusts `X-Forwarded-For` only from proxies."""

    def __init__(self, trusted_proxies: Sequence[Network] = ()) -> None:
        self._trusted = tuple(trusted_proxies)

    def _is_trusted(self, address: Address) -> bool:
        return any(address in network for network in self._trusted)

    def __call__(self, connection: HTTPConnection) -> str | None:
        """The client's IP address as text, or `None` if the request has no peer."""
        if connection.client is None:
            return None
        peer = _address(connection.client.host)
        if peer is None:
            return connection.client.host or None
        if not self._is_trusted(peer):
            return str(peer)
        client = peer
        for entry in reversed(
            list(_forwarded_for(connection.headers.getlist("x-forwarded-for")))
        ):
            address = _address(entry)
            if address is None:
                # A trusted proxy passed on something that isn't an address: stop
                # at the last hop we can vouch for.
                break
            client = address
            if not self._is_trusted(address):
                break
        return str(client)


def _forwarded_for(headers: Iterable[str]) -> Iterable[str]:
    for header in headers:
        for entry in header.split(","):
            if entry.strip():
                yield entry
