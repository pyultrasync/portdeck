"""One in-flight read per key: concurrent callers of one key share one call and its result."""

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future


class SharedReads:
    """Runs read() once per key at a time; a caller arriving while that call runs gets its result
    or its exception. Nothing is kept once the call ends, so the next caller reads afresh."""

    def __init__(self, joined: Callable[[Hashable], None] | None = None) -> None:
        self._lock = threading.Lock()
        self._running: dict[Hashable, Future] = {}
        self._joined = joined

    def run(self, key: Hashable, read: Callable[[], object]) -> object:
        with self._lock:
            future = self._running.get(key)
            leader = future is None
            if leader:
                future = Future()
                self._running[key] = future
        if not leader:
            if self._joined is not None:
                self._joined(key)
            return future.result()
        try:
            result = read()
        except BaseException as error:
            with self._lock:
                del self._running[key]
            future.set_exception(error)
            raise
        with self._lock:
            del self._running[key]
        future.set_result(result)
        return result
