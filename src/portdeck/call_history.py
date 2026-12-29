"""The calls the proxy sent, kept per service in memory only and never written anywhere.

A record is handed method, path, query, body and status alone, never a request or a header.
"""

import threading
from collections import deque
from dataclasses import dataclass, field

CALL_HISTORY_MAX = 50
CALL_BODY_MAX = 65536  # bytes


@dataclass(frozen=True)
class Call:
    """One sent call.

    body holds at most CALL_BODY_MAX bytes and body_cut says more was sent. answered is
    False when no upstream answer came and status is portdeck's own. query and body are
    left out of the repr.
    """

    method: str
    path: str
    query: str = field(repr=False)
    body: bytes = field(repr=False)
    body_cut: bool
    status: int
    answered: bool


class CallHistory:
    """The newest calls of each service."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: dict[str, deque[Call]] = {}

    def record(
        self,
        service: str,
        method: str,
        path: str,
        query: str,
        body: bytes,
        status: int,
        answered: bool,
    ) -> None:
        call = Call(
            method,
            path,
            query,
            body[:CALL_BODY_MAX],
            len(body) > CALL_BODY_MAX,
            status,
            answered,
        )
        with self._lock:
            self._calls.setdefault(service, deque(maxlen=CALL_HISTORY_MAX)).append(call)

    def calls(self, service: str) -> tuple[Call, ...]:
        """The service's calls, oldest first."""
        with self._lock:
            return tuple(self._calls.get(service, ()))

    def drop(self, service: str) -> None:
        with self._lock:
            self._calls.pop(service, None)
