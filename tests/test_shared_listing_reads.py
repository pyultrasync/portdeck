"""Concurrent listings of one context and namespace share one set of kubectl reads; kubectl
is reached only through the one fake in tests/conftest.py."""

import threading
from pathlib import Path

from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.forward import REASON_LIST_FAILED, list_argv, list_service_names
from portdeck.proxy import DISCOVERY_PATH, build_app
from portdeck.settings import Settings
from portdeck.shared_reads import SharedReads

CTX = "invented-ctx-east"
NS = "demo"
OTHER_NS = "sample"
ON = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    discovery_contexts=("invented-ctx-east", "invented-ctx-west"),
)
LISTED = (["service/demo-orders", "service/sample-billing"], 0)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _list(client: TestClient, token: str, namespace: str = NS):
    return client.get(
        DISCOVERY_PATH,
        params={"context": CTX, "namespace": namespace},
        headers={"x-portdeck-token": token},
    )


class Gate:
    """Wraps a read(context, namespace): records each call, reports it entered, then holds it
    until released."""

    def __init__(self, read):
        self._read = read
        self.calls: list[tuple[str, str]] = []
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, context: str, namespace: str):
        self.calls.append((context, namespace))
        self.entered.set()
        assert self.release.wait(5)
        return self._read(context, namespace)


def _hooked(monkeypatch) -> threading.Event:
    """Makes every app built after this report each joined caller on the returned Event."""
    joined = threading.Event()
    monkeypatch.setattr(proxy, "SharedReads", lambda: SharedReads(joined=lambda key: joined.set()))
    return joined


def _in_thread(app, token: str, namespace: str, out: list) -> threading.Thread:
    thread = threading.Thread(target=lambda: out.append(_list(_client(app), token, namespace)))
    thread.start()
    return thread


def _join(*threads: threading.Thread) -> None:
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()


def test_two_concurrent_listings_of_one_key_share_one_set_of_reads(kubectl, monkeypatch):
    """Fails if a listing that arrives while one for the same pair is reading reads again."""
    kubectl.respond("services", LISTED)
    readiness_calls = []

    def readiness(context, namespace, names):
        readiness_calls.append((context, namespace, names))
        return ("ready",) * len(names)

    joined = _hooked(monkeypatch)
    gate = Gate(list_service_names)
    app = build_app((), ON, list_services=gate, read_readiness=readiness)
    token = _token(_client(app))
    out: list = []
    first = _in_thread(app, token, NS, out)
    assert gate.entered.wait(5)
    second = _in_thread(app, token, NS, out)
    assert joined.wait(5)
    gate.release.set()
    _join(first, second)
    assert kubectl.calls == [list_argv(CTX, NS)]
    assert gate.calls == [(CTX, NS)]
    assert readiness_calls == [(CTX, NS, ("demo-orders", "sample-billing"))]
    expected = [
        {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": False},
        {"name": "sample-billing", "readiness": "ready", "reason": None, "registered": False},
    ]
    assert [answer.status_code for answer in out] == [200, 200]
    assert [answer.json() for answer in out] == [expected, expected]


def test_listings_of_two_keys_do_not_wait_on_each_other(monkeypatch):
    """Fails if listings of different pairs share one lock or one read."""
    joined = _hooked(monkeypatch)
    gate = Gate(lambda context, namespace: ("demo-orders",))

    def listing(context, namespace):
        if namespace == NS:
            return gate(context, namespace)
        return ("sample-billing",)

    app = build_app((), ON, list_services=listing)
    token = _token(_client(app))
    out: list = []
    held = _in_thread(app, token, NS, out)
    assert gate.entered.wait(5)
    other = _list(_client(app), token, OTHER_NS)
    assert other.status_code == 200
    assert other.json() == ["sample-billing"]
    assert held.is_alive()
    assert not gate.release.is_set()
    assert not joined.is_set()
    gate.release.set()
    _join(held)
    assert [answer.status_code for answer in out] == [200]


def test_a_later_listing_after_the_reads_end_reads_afresh(kubectl):
    """Fails if a finished listing's names are kept and answered to a later listing."""
    kubectl.respond("services", LISTED, LISTED)
    client = _client(build_app((), ON, list_services=list_service_names))
    token = _token(client)
    first = _list(client, token)
    second = _list(client, token)
    assert kubectl.calls == [list_argv(CTX, NS)] * 2
    assert [first.status_code, second.status_code] == [200, 200]
    assert first.json() == second.json()


def test_a_shared_failure_reaches_every_joined_caller_and_is_not_kept(monkeypatch):
    """Fails if a joined caller misses the shared failure, or the failure is kept afterwards."""
    joined = _hooked(monkeypatch)
    gate = Gate(lambda context, namespace: REASON_LIST_FAILED)
    app = build_app((), ON, list_services=gate)
    token = _token(_client(app))
    out: list = []
    first = _in_thread(app, token, NS, out)
    assert gate.entered.wait(5)
    second = _in_thread(app, token, NS, out)
    assert joined.wait(5)
    gate.release.set()
    _join(first, second)
    assert [answer.status_code for answer in out] == [502, 502]
    assert out[0].text == out[1].text
    assert REASON_LIST_FAILED in out[0].text
    assert len(gate.calls) == 1
    assert _list(_client(app), token).status_code == 502
    assert len(gate.calls) == 2


def test_an_exception_reaches_the_joined_caller_and_the_next_run_reads_afresh():
    """Fails if a joined caller misses the leader's exception, or the failed entry is kept."""
    joined = threading.Event()
    shared = SharedReads(joined=lambda key: joined.set())
    entered = threading.Event()
    release = threading.Event()

    def failing():
        entered.set()
        assert release.wait(5)
        raise RuntimeError("invented failure")

    caught: list = []

    def call(read):
        try:
            shared.run("key", read)
        except RuntimeError as error:
            caught.append(error)

    leader = threading.Thread(target=call, args=(failing,))
    leader.start()
    assert entered.wait(5)
    follower = threading.Thread(target=call, args=(lambda: "unread",))
    follower.start()
    assert joined.wait(5)
    release.set()
    _join(leader, follower)
    assert len(caught) == 2
    assert caught[0] is caught[1]
    assert str(caught[0]) == "invented failure"
    assert shared.run("key", lambda: "fresh") == "fresh"


def test_a_lone_caller_never_joins():
    """Fails if a caller with no read running is reported as joined, or a result is kept."""
    hooked: list = []
    shared = SharedReads(joined=hooked.append)
    reads: list = []

    def read():
        reads.append(len(reads))
        return f"result-{len(reads)}"

    assert shared.run("key", read) == "result-1"
    assert shared.run("key", read) == "result-2"
    assert reads == [0, 1]
    assert hooked == []
