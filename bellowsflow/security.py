"""SSRF guard for the http_request node.

Before any real HTTP request is made, the target URL is checked:

- scheme must be http or https
- the hostname is resolved; if ANY resolved address is loopback, private,
  link-local, multicast, or reserved, the request is blocked unless the
  run was started with the workflow's "allow local network" flag on.

Simulation runs never reach this code because they never send requests.
"""
import ipaddress
import socket
from urllib.parse import urlparse


class SSRFError(Exception):
    pass


def check_url(url, allow_local_network=False):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"URL scheme '{parsed.scheme}' is not allowed; use http or https.")
    host = parsed.hostname
    if not host:
        raise SSRFError("URL has no hostname.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise SSRFError(f"Cannot resolve hostname '{host}': {exc}") from exc
    blocked = []
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (ip.is_loopback or ip.is_private or ip.is_link_local
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified):
            blocked.append(ip_str)
    if blocked and not allow_local_network:
        raise SSRFError(
            f"Blocked: '{host}' resolves to a local/private address "
            f"({', '.join(sorted(set(blocked)))}). Enable the workflow's "
            "'allow local network' option to permit local targets."
        )
    return True
