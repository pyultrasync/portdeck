"""The one place portdeck asks whether a local port is free or held, or whether anything
answers at an address; tests replace port_free, bindable and answers in tests/conftest.py, so
no test opens a socket."""

import socket
from urllib.parse import urlsplit

from portdeck.proxy import LOOPBACK_HOST
from portdeck.registry import ADDRESS_SCHEMES

WILDCARD_HOST = "0.0.0.0"
PAGE_HOSTS = (LOOPBACK_HOST, WILDCARD_HOST)


def port_free(port: int) -> bool:
    """True when a listener could bind LOOPBACK_HOST:port now; the probe is closed at once."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((LOOPBACK_HOST, port))
        except OSError:
            return False
    return True


def bindable(host: str, port: int) -> bool:
    """True when a listener could bind host:port now; the probe is closed at once."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def held_on(port: int) -> str | None:
    """The first of PAGE_HOSTS, in order, that a listener could not bind on `port` now; None
    when every one binds. Both are probed because on some systems one binds while the other is
    held."""
    for host in PAGE_HOSTS:
        if not bindable(host, port):
            return host
    return None


ANSWER_TIMEOUT = 3


def address_target(address: str) -> tuple[str, int]:
    """The host and port a connect check at `address` dials: its port, or its scheme's default
    when none is given. Resolves no name."""
    parts = urlsplit(address)
    port = parts.port if parts.port is not None else ADDRESS_SCHEMES[parts.scheme]
    return parts.hostname, port


def answers(address: str) -> bool:
    """True when anything accepts a TCP connection at address_target(address) within
    ANSWER_TIMEOUT s; sends no bytes and closes the connection at once. Tests replace it."""
    try:
        with socket.create_connection(address_target(address), timeout=ANSWER_TIMEOUT):
            return True
    except OSError:
        return False
