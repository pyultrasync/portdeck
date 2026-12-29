"""Each page load checks every held address service once. Address checks are answered only by
the conftest port stand-in and kubectl only by the conftest fake; no test reaches an address."""

import threading
from pathlib import Path

import pytest
from page_harness import run_page
from starlette.testclient import TestClient

from portdeck import cli, forward
from portdeck.forward import REASON_NOT_ANSWERING
from portdeck.proxy import (
    ADDRESS_REFUSED,
    ADDRESS_REFUSED_STATUS,
    CATALOG_LOAD_AGAIN,
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    FREE_LABEL,
    HISTORY_LABEL,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

LEDGER = "http://127.0.0.1:18090"
AUDIT = "http://127.0.0.1:18091"
ORDERS = Service(
    name="demo-orders",
    context="demo-cluster",
    namespace="demo",
    target="svc/demo-orders",
    remote_port=8080,
    local_port=18080,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
)
ORDERS_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
LEDGER_TOML = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    f'address = "{LEDGER}"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
AUDIT_TOML = (
    "[[services]]\n"
    'name = "demo-audit"\n'
    f'address = "{AUDIT}"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


def _address(name: str, address: str) -> Service:
    return Service(
        name=name,
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
        address=address,
    )


def _app(services, stop, path=Path("/nonexistent"), **kw):
    return build_app(
        tuple(services),
        Settings(port=9123, registry_path=path, page_forward=True),
        live=stop.live,
        page_forward=(lambda s: None, lambda s: None),
        address_check=lambda s: forward.check_address(s, stop),
        **kw,
    )


def _client(app, client=("127.0.0.1", 50000)):
    return TestClient(app, base_url="http://127.0.0.1:9123", client=client)


def _token(text: str) -> str:
    return text.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _state(client: TestClient, token: str, name: str) -> str:
    response = client.get("/status", headers={TOKEN_HEADER: token})
    assert response.status_code == 200
    return next(row["state"] for row in response.json() if row["name"] == name)


def test_a_page_load_checks_each_address_service_once(port_check, kubectl):
    """Fails if a page load misses an address service, checks one twice, or runs kubectl."""
    stop = forward.Stop()
    client = _client(
        _app((ORDERS, _address("demo-ledger", LEDGER), _address("demo-audit", AUDIT)), stop)
    )
    assert client.get("/").status_code == 200
    assert sorted(port_check.reached) == [LEDGER, AUDIT]
    assert kubectl.calls == []


@pytest.mark.parametrize("first_open", [False, True])
def test_each_page_load_moves_the_state_both_ways(port_check, first_open):
    """Fails if a page load does not refresh an address service's state in either direction."""
    if first_open:
        port_check.answering.add(LEDGER)
    stop = forward.Stop()
    client = _client(_app((_address("demo-ledger", LEDGER),), stop))
    states = []
    for _ in range(2):
        page = client.get("/")
        assert page.status_code == 200
        states.append(_state(client, _token(page.text), "demo-ledger"))
        if LEDGER in port_check.answering:
            port_check.answering.discard(LEDGER)
        else:
            port_check.answering.add(LEDGER)
    expected = ["running", "not-answering"] if first_open else ["not-answering", "running"]
    assert states == expected
    assert port_check.reached == [LEDGER, LEDGER]


def test_status_reads_never_check(port_check):
    """Fails if a /status read checks an address service."""
    stop = forward.Stop()
    client = _client(_app((ORDERS, _address("demo-ledger", LEDGER)), stop))
    token = _token(client.get("/").text)
    for _ in range(5):
        assert client.get("/status", headers={TOKEN_HEADER: token}).status_code == 200
    assert port_check.reached == [LEDGER]


def test_a_refused_page_request_checks_nothing(port_check):
    """Fails if a page request refused for its origin or Host checks an address service."""
    stop = forward.Stop()
    app = _app((_address("demo-ledger", LEDGER),), stop)
    assert _client(app, client=("10.0.0.5", 50000)).get("/").status_code == 403
    assert _client(app).get("/", headers={"host": "evil.test"}).status_code >= 400
    assert port_check.reached == []


def test_a_not_answering_address_row_keeps_load_again(port_check):
    """Fails if a not-answering address row loses load again, or a not-started Kubernetes row
    gains it."""
    stop = forward.Stop()
    app = _app((ORDERS, _address("demo-ledger", LEDGER)), stop)
    routes = {
        "GET /status": [
            [
                200,
                [
                    {
                        "name": "demo-orders",
                        "state": STATUS_NOT_STARTED,
                        "reason": REASON_NOT_STARTED,
                    },
                    {
                        "name": "demo-ledger",
                        "state": "not-answering",
                        "reason": REASON_NOT_ANSWERING,
                    },
                ],
            ]
        ],
        "GET /spec/demo-orders": [
            [
                FORWARD_NOT_RUNNING_STATUS,
                FORWARD_NOT_RUNNING.format(
                    name="demo-orders", state=STATUS_NOT_STARTED, reason=REASON_NOT_STARTED
                ),
            ]
        ],
        "GET /spec/demo-ledger": [
            [ADDRESS_REFUSED_STATUS, ADDRESS_REFUSED.format(name="demo-ledger", address=LEDGER)]
        ],
    }
    steps = (
        "await settle();\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS});\n"
        "emit(Array.from($$('#portdeck-catalog tbody tr')).map((row) => "
        "Array.from(row.querySelector('td[data-col=\"document\"]').querySelectorAll('button'))"
        ".map((b) => b.textContent)));\n"
    )
    out = run_page(app, routes, steps)
    assert out["result"] == [
        [HISTORY_LABEL, FREE_LABEL], [CATALOG_LOAD_AGAIN, HISTORY_LABEL, FREE_LABEL]
    ]
    assert sorted(port_check.reached) == [LEDGER]


def test_load_again_checks_only_that_service(port_check):
    """Fails if the one request a load again press sends checks any service but its own."""
    stop = forward.Stop()
    client = _client(
        _app((ORDERS, _address("demo-ledger", LEDGER), _address("demo-audit", AUDIT)), stop)
    )
    token = _token(client.get("/").text)
    port_check.reached.clear()
    response = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert response.status_code == ADDRESS_REFUSED_STATUS
    assert response.text == ADDRESS_REFUSED.format(name="demo-ledger", address=LEDGER)
    assert port_check.reached == [LEDGER]


def test_a_removed_address_service_is_never_checked_again(port_check, tmp_path):
    """Fails if a page load checks an address service the services file no longer names."""
    path = tmp_path / "services.toml"
    path.write_text(ORDERS_TOML + "\n" + LEDGER_TOML + "\n" + AUDIT_TOML)
    dropped: list[Service] = []
    stop = forward.Stop()
    app = _app(
        (ORDERS, _address("demo-ledger", LEDGER), _address("demo-audit", AUDIT)),
        stop,
        path,
        services_file=path,
        drop_removed=dropped.append,
    )
    client = _client(app)
    token = _token(client.get("/").text)
    headers = {TOKEN_HEADER: token}
    path.write_text(ORDERS_TOML + "\n" + AUDIT_TOML)
    port_check.reached.clear()
    page = client.get("/")
    assert page.status_code == 200
    assert "demo-ledger" not in page.text
    status = client.get("/status", headers=headers)
    assert [row["name"] for row in status.json()] == ["demo-orders", "demo-audit"]
    for url in ("/spec/demo-ledger", "/proxy/demo-ledger/v1/items"):
        response = client.get(url, headers=headers)
        assert response.status_code == 404
        assert response.text == "unknown service: demo-ledger"
    assert port_check.reached == [AUDIT]
    assert [s.name for s in dropped] == ["demo-ledger"]


def test_up_page_load_checks_and_kubectl_never_names_an_address(
    tmp_path, monkeypatch, kubectl, port_check
):
    """Fails if up does not wire the page-load check, a /status read checks an address, or
    kubectl is run for an address service."""
    path = tmp_path / "services.toml"
    path.write_text(ORDERS_TOML + "\n" + LEDGER_TOML + "\n" + AUDIT_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "0")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)

    def runner(app, host, port):
        for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
            worker.join(timeout=5)
            assert not worker.is_alive()
        n = len(port_check.reached)
        assert n == 2
        client = _client(app)
        token = _token(client.get("/").text)
        assert sorted(port_check.reached[n:]) == [LEDGER, AUDIT]
        after_page = len(port_check.reached)
        for _ in range(5):
            assert client.get("/status", headers={TOKEN_HEADER: token}).status_code == 200
        assert len(port_check.reached) == after_page
        names = ("demo-ledger", "demo-audit", LEDGER, AUDIT)
        assert not any(name in a for argv in kubectl.calls for a in argv for name in names)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
