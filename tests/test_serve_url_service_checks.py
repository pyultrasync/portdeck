"""Under `portdeck serve`, address services are checked on demand, as under `portdeck up`: each
page load checks every address entry, and each spec or relay request checks only its own entry.
Checks go through the one port stand-in in tests/conftest.py, upstreams are an in-process
MockTransport, kubectl is only the conftest fake, and serve starts no timer or thread."""

import json
import threading

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import REASON_ANSWERED, REASON_NOT_ANSWERING
from portdeck.proxy import (
    ADDRESS_REFUSED,
    ADDRESS_REFUSED_STATUS,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
)

LEDGER = "http://127.0.0.1:18090"
AUDIT = "http://127.0.0.1:18091"
DOC = {"openapi": "3.0.0", "info": {"title": "t", "version": "1"}, "paths": {}}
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
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
AUDIT_TOML = (
    "[[services]]\n"
    'name = "demo-audit"\n'
    f'address = "{AUDIT}"\n'
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


def _serve(monkeypatch, tmp_path, toml, handler=None, on_run=None):
    path = tmp_path / "services.toml"
    path.write_text(toml)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    if handler is not None:
        real = cli.build_app
        monkeypatch.setattr(
            cli,
            "build_app",
            lambda *a, **kw: real(*a, transport=httpx.MockTransport(handler), **kw),
        )
    held = {}

    def runner(app, host, port):
        if on_run is not None:
            on_run()
        held["app"] = app

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as ended:
        cli.main(["serve"])
    assert ended.value.code == 0
    return TestClient(held["app"], base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(page_text):
    return page_text.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _state(client, token, name):
    response = client.get("/status", headers={TOKEN_HEADER: token})
    assert response.status_code == 200
    entry = next(e for e in response.json() if e["name"] == name)
    return (entry["state"], entry["reason"])


def _recording_handler():
    recorded = []

    def handler(request):
        recorded.append(request)
        return httpx.Response(200, content=json.dumps(DOC).encode())

    return handler, recorded


def test_serve_page_load_moves_a_url_row_both_ways(port_check, kubectl, monkeypatch, tmp_path):
    client = _serve(monkeypatch, tmp_path, ORDERS_TOML + LEDGER_TOML)
    port_check.answering.add(LEDGER)
    token = _token(client.get("/").text)
    assert _state(client, token, "demo-ledger") == ("running", REASON_ANSWERED)
    assert _state(client, token, "demo-orders") == (STATUS_NOT_STARTED, REASON_NOT_STARTED)
    port_check.answering.discard(LEDGER)
    token = _token(client.get("/").text)
    assert _state(client, token, "demo-ledger") == ("not-answering", REASON_NOT_ANSWERING)
    assert port_check.reached == [LEDGER, LEDGER]
    assert kubectl.calls == []


def _checks_only_that_service(port_check, kubectl, monkeypatch, tmp_path, path):
    handler, recorded = _recording_handler()
    toml = ORDERS_TOML + LEDGER_TOML + AUDIT_TOML
    client = _serve(monkeypatch, tmp_path, toml, handler=handler)
    token = _token(client.get("/").text)
    port_check.reached.clear()
    headers = {TOKEN_HEADER: token}
    refusal = ADDRESS_REFUSED.format(name="demo-ledger", address=LEDGER)

    refused = client.get(path, headers=headers)
    assert refused.status_code == ADDRESS_REFUSED_STATUS
    assert refused.text == refusal
    assert recorded == []
    assert _state(client, token, "demo-ledger") == ("not-answering", REASON_NOT_ANSWERING)

    port_check.answering.add(LEDGER)
    answered = client.get(path, headers=headers)
    assert answered.status_code == 200
    assert _state(client, token, "demo-ledger") == ("running", REASON_ANSWERED)

    port_check.answering.discard(LEDGER)
    refused = client.get(path, headers=headers)
    assert refused.status_code == ADDRESS_REFUSED_STATUS
    assert refused.text == refusal
    assert _state(client, token, "demo-ledger") == ("not-answering", REASON_NOT_ANSWERING)

    assert port_check.reached == [LEDGER] * 3
    assert AUDIT not in port_check.reached
    assert kubectl.calls == []
    return recorded


def test_serve_document_request_checks_only_that_service(
    port_check, kubectl, monkeypatch, tmp_path
):
    _checks_only_that_service(port_check, kubectl, monkeypatch, tmp_path, "/spec/demo-ledger")


def test_serve_proxied_call_checks_only_that_service(port_check, kubectl, monkeypatch, tmp_path):
    recorded = _checks_only_that_service(
        port_check, kubectl, monkeypatch, tmp_path, "/proxy/demo-ledger/v1/items"
    )
    assert str(recorded[-1].url) == LEDGER + "/v1/items"


def test_serve_starts_no_timer_or_thread(port_check, kubectl, monkeypatch, tmp_path):
    before = {t.ident for t in threading.enumerate()}

    def no_new_thread():
        assert {t.ident for t in threading.enumerate()} == before

    client = _serve(monkeypatch, tmp_path, ORDERS_TOML + LEDGER_TOML, on_run=no_new_thread)
    token = _token(client.get("/").text)
    n = len(port_check.reached)
    for _ in range(5):
        response = client.get("/status", headers={TOKEN_HEADER: token})
        assert response.status_code == 200
    assert len(port_check.reached) == n
