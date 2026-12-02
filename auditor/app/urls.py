"""
urls.py — clean up user input and block dangerous URLs.

LESSON: SSRF (Server-Side Request Forgery).
Our server visits whatever URL a stranger sends it. If someone sends
  http://localhost:8000/admin   or   http://169.254.169.254/  (cloud metadata!)
our server would happily fetch its OWN private stuff and screenshot it back to them.
So before fetching, we resolve the hostname to IP addresses and refuse anything
private/loopback/link-local. This is a real interview question — know it.
"""

import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

from app.config import settings


class UnsafeURLError(ValueError):
    """Raised when a URL is malformed or points somewhere we refuse to go."""


def normalize_url(raw: str) -> str:
    """'Nokto.in/' -> 'https://nokto.in/'. Adds a scheme, lowercases the host, drops #fragments."""
    raw = raw.strip()
    if not raw:
        raise UnsafeURLError("Empty URL")
    if "://" not in raw:
        raw = "https://" + raw  # assume https; the browser will follow redirects if needed

    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURLError(f"Only http/https URLs are allowed, got '{parts.scheme}'")
    if not parts.hostname:
        raise UnsafeURLError("URL has no hostname")

    host = parts.hostname.lower()
    try:
        port = parts.port  # raises ValueError on junk like "javascript:alert(1)" -> host "javascript", port "alert(1)"
    except ValueError as e:
        raise UnsafeURLError(f"Invalid URL: {raw}") from e
    netloc = host if port is None else f"{host}:{port}"
    path = parts.path or "/"
    return urlunsplit((parts.scheme, netloc, path, parts.query, ""))  # "" drops the #fragment


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.is_global and not addr.is_multicast


def assert_public_url(url: str) -> None:
    """Resolve the host and make sure EVERY address it maps to is public internet."""
    if settings.allow_private_hosts:
        return
    host = urlsplit(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise UnsafeURLError(f"Could not resolve '{host}' — is the domain correct?") from e

    ips = {info[4][0] for info in infos}
    bad = [ip for ip in ips if not _is_public_ip(ip)]
    if bad:
        raise UnsafeURLError(f"'{host}' resolves to a private address; refusing to fetch it")


def prepare_url(raw: str) -> str:
    """Normalise + safety-check in one call. Use this at every entry point."""
    url = normalize_url(raw)
    assert_public_url(url)
    return url
