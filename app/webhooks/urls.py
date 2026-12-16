"""Where a webhook may point, so it can't turn the server against its own network (SSRF)."""

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURL(ValueError):
    pass


_LOCAL_NAMES = ("localhost", "localhost.localdomain")


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast


def check_url(url: str, allow_private: bool) -> None:
    """Raise `UnsafeURL` unless `url` is an https URL to a host that isn't obviously private.

    A host name is only resolved when the event is sent (`check_resolved_host`), since the
    address behind it can change after the webhook is saved.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("the URL must start with https:// and name a host")
    if parts.username or parts.password:
        raise UnsafeURL("put credentials in the receiver, not in the URL")
    if allow_private:
        return
    if parts.scheme != "https":
        raise UnsafeURL("the URL must use https")
    host = parts.hostname.rstrip(".").lower()
    if host in _LOCAL_NAMES or host.endswith(".localhost"):
        raise UnsafeURL("the URL points to this machine")
    try:
        public = _is_public(host)
    except ValueError:
        return  # a name, checked when it is resolved
    if not public:
        raise UnsafeURL("the URL points to a private address")


def check_resolved_host(host: str, port: int, allow_private: bool) -> None:
    """Raise `UnsafeURL` if `host` resolves to any address that isn't public."""
    if allow_private:
        return
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeURL(f"cannot resolve {host}") from exc
    for *_, sockaddr in infos:
        if not _is_public(str(sockaddr[0])):
            raise UnsafeURL(f"{host} resolves to a private address")
