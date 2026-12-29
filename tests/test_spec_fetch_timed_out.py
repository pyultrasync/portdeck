"""The spec fetch is bounded and a silent upstream is final with its own line, a refusal stays
retried, and the relay waits as long as the service states, 30 s when it states none."""

import dataclasses
import json
from pathlib import Path

import httpx
import pytest
from page_harness import DOC, SERVICES, run_page
from starlette.testclient import TestClient

from portdeck.proxy import (
    CATALOG_EVERY_MS,
    CATALOG_LOAD_AGAIN,
    CATALOG_LOADED,
    CATALOG_NOT_LOADED,
    LOAD_EVERY_MS,
    LOAD_GAVE_UP,
    RELAY_TIMED_OUT,
    SPEC_FETCH_TIMEOUT,
    SPEC_FINAL_STATUS,
    SPEC_TIMED_OUT,
    _viewer_document,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SERVICE = Service(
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
LEDGER = Service(
    name="ledger",
    address="http://ledger.example:8080",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
)
both_kinds = pytest.mark.parametrize("service", [SERVICE, LEDGER], ids=lambda s: s.name)
P = "spec unavailable for demo-orders: "
TIMED = P + "no answer from 127.0.0.1:18080 within 10 s"
NOTHING = P + "nothing answering on 127.0.0.1:18080; is portdeck forward running?"
BOUND = {k: SPEC_FETCH_TIMEOUT for k in ("connect", "read", "write", "pool")}
LOAD_TEXTS = (
    '$$("p").filter((p) => p.parentElement.id !== "portdeck-empty-card")'
    '.map((p) => p.textContent).filter((t) => t !== "")'
)


def _client(handler, service=SERVICE):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app((service,), SETTINGS, transport=httpx.MockTransport(record))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, calls, token


def _get_spec(handler):
    client, calls, token = _client(handler)
    return client.get("/spec/demo-orders", headers={"x-portdeck-token": token}), calls


def test_the_spec_bound_is_a_short_named_constant():
    assert SPEC_FETCH_TIMEOUT == 10.0
    assert 0 < SPEC_FETCH_TIMEOUT < 15


@pytest.mark.parametrize(
    "exc", (httpx.ReadTimeout, httpx.WriteTimeout, httpx.ConnectTimeout, httpx.PoolTimeout)
)
def test_a_silent_upstream_is_final_with_the_timed_out_line(exc):
    def handler(request):
        raise exc("timed out", request=request)

    response, calls = _get_spec(handler)
    assert response.status_code == SPEC_FINAL_STATUS
    expected = SPEC_TIMED_OUT.format(
        name="demo-orders", address="127.0.0.1:18080", seconds=SPEC_FETCH_TIMEOUT
    )
    assert response.text == TIMED == expected
    assert "nothing answering" not in response.text
    assert "\n" not in response.text
    assert len(calls) == 1
    assert calls[0].extensions["timeout"] == BOUND


def test_a_refused_connection_stays_502_nothing_answering():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    response, calls = _get_spec(handler)
    assert response.status_code == 502
    assert response.text == NOTHING
    assert len(calls) == 1


def test_a_document_within_the_bound_loads():
    response, calls = _get_spec(lambda request: httpx.Response(200, content=json.dumps(DOC)))
    assert response.status_code == 200
    assert response.json() == json.loads(_viewer_document(DOC))
    assert calls[0].extensions["timeout"] == BOUND


def _relay(handler, service=SERVICE):
    client, calls, token = _client(handler, service)
    response = client.get(f"/proxy/{service.name}/x", headers={"x-portdeck-token": token})
    history = client.app.state.call_history.calls(service.name)
    return response, calls, [(c.status, c.answered) for c in history]


@both_kinds
def test_the_relay_waits_as_long_as_the_service_states_and_30_s_by_default(service):
    stated = dataclasses.replace(service, call_wait_seconds=120)
    for relayed, seconds in ((service, 30), (stated, 120)):
        response, calls, _ = _relay(lambda request: httpx.Response(200, content=b"ok"), relayed)
        assert response.status_code == 200
        assert calls[0].extensions["timeout"] == {k: seconds for k in BOUND}


def test_the_spec_fetch_never_uses_the_stated_wait():
    client, calls, token = _client(
        lambda request: httpx.Response(200, content=json.dumps(DOC)),
        dataclasses.replace(SERVICE, call_wait_seconds=120),
    )
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": token})
    assert response.status_code == 200
    assert calls[0].extensions["timeout"] == BOUND


@both_kinds
@pytest.mark.parametrize("exc", (httpx.ReadTimeout, httpx.WriteTimeout))
def test_a_call_that_outlasts_its_wait_is_refused_by_name(service, exc):
    def handler(request):
        raise exc("timed out", request=request)

    response, calls, history = _relay(
        handler, dataclasses.replace(service, call_wait_seconds=45)
    )
    assert response.status_code == 502
    assert response.headers["x-portdeck-refused"] == "1"
    assert response.text == (
        f"upstream timed out: {service.name}: it kept portdeck waiting longer than 45 s"
    )
    assert len(calls) == 1
    assert history == [(502, False)]


def test_silence_in_the_middle_of_an_answer_is_timed_out():
    class Stalls(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"part"
            raise httpx.ReadTimeout("timed out")

    response, _, history = _relay(lambda request: httpx.Response(200, stream=Stalls()))
    assert response.status_code == 502
    assert response.text == RELAY_TIMED_OUT.format(name="demo-orders", seconds=30)
    assert history == [(502, False)]


@both_kinds
@pytest.mark.parametrize("exc", (httpx.ConnectError, httpx.ConnectTimeout))
def test_a_connection_never_made_stays_unreachable(service, exc):
    def handler(request):
        raise exc("no connection", request=request)

    response, _, history = _relay(handler, service)
    assert response.status_code == 502
    assert response.text == f"upstream unreachable: {service.name}"
    assert history == [(502, False)]


def test_the_design_names_the_timed_out_refusal():
    text = (ROOT / "docs" / "DESIGN.md").read_text()
    section = text.split("\n### Spec refusals: final and retried\n", 1)[1].split("\n#", 1)[0]
    section = " ".join(section.split())
    assert "`SPEC_FETCH_TIMEOUT` (10 s)" in section
    assert "`SPEC_TIMED_OUT`" in section
    assert (
        "A service may state its own wait for its proxied calls with `callWaitSeconds`" in section
    )
    assert "the default is 30 s" in section
    assert "outlasts its wait, before or in the middle of the answer, is refused by name" in section
    assert RELAY_TIMED_OUT.format(name="<name>", seconds="<seconds>") in section


def _run(demo_orders: list, steps: str) -> dict:
    routes = {
        "GET /status": [[200, []]],
        "GET /spec/sample-billing": [[200, json.dumps(DOC)]],
        "GET /spec/demo-orders": demo_orders,
    }
    return run_page(build_app(SERVICES, SETTINGS), routes, steps)


def _spec_calls(out: dict) -> int:
    return sum(1 for c in out["calls"] if c["path"] == "/spec/demo-orders")


def test_page_shows_timed_out_once_and_does_not_retry(kubectl):
    steps = (
        "await settle();\n"
        f"await tick({LOAD_EVERY_MS * 3});\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({document: partText(0, "document", "outcome"), load: ' + LOAD_TEXTS + ","
        " again: $$('#portdeck-catalog tbody tr')[0].querySelector('button').textContent});\n"
    )
    out = _run([[SPEC_FINAL_STATUS, TIMED]], steps)
    result = out["result"]
    assert _spec_calls(out) == 1
    assert result["document"].startswith(CATALOG_NOT_LOADED + TIMED)
    assert LOAD_GAVE_UP not in result["document"]
    assert result["load"] == []
    assert result["again"] == CATALOG_LOAD_AGAIN
    assert kubectl.calls == []


def test_page_still_retries_nothing_answering(kubectl):
    steps = (
        "await settle();\n"
        "const first = " + LOAD_TEXTS + ";\n"
        f"await tick({LOAD_EVERY_MS});\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({first, row: [partText(0, "document", "outcome"),'
        ' partText(0, "document", "count")]});\n'
    )
    out = _run([[502, NOTHING], [200, json.dumps(DOC)]], steps)
    first = out["result"]["first"]
    assert first == []
    assert _spec_calls(out) == 2
    assert out["result"]["row"] == [CATALOG_LOADED, "3"]
    assert kubectl.calls == []


def test_load_again_after_timed_out_fetches_once(kubectl):
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        "await click($$('#portdeck-catalog tbody tr')[0].querySelector('button'));\n"
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit([partText(0, "document", "outcome"), partText(0, "document", "count")]);\n'
    )
    out = _run([[SPEC_FINAL_STATUS, TIMED], [200, json.dumps(DOC)]], steps)
    assert _spec_calls(out) == 2
    assert out["result"] == [CATALOG_LOADED, "3"]
    assert kubectl.calls == []
