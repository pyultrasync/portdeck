"""The refusal of the document and proxy routes for a service whose forward is not running.

No socket is opened and no kubectl runs: the app runs under TestClient, upstream calls reach a
mock transport, and the forward state is a lambda over LiveState.
"""

import dataclasses
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_RUNNING,
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    PAGE,
    REASON_NOT_STARTED,
    REQUEST_HEADER,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import SWITCH_OFF, SWITCH_ON, Settings, SettingsError, load_settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)
ON = dataclasses.replace(SETTINGS, refuse_not_forwarded=True)
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="invented-ns",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18091,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-east",
        namespace="invented-ns",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18092,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
UPSTREAM_BODY = b'{"openapi":"3.0.0","paths":{}}'
NOT_RUNNING = [s for s in forward.LIVE_STATES if s != "running"]


def _setup(settings: Settings, live, services=SERVICES):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, headers={"x-upstream": "1"}, content=UPSTREAM_BODY)

    app = build_app(services, settings, transport=httpx.MockTransport(record), live=live)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _get(client: TestClient, path: str) -> httpx.Response:
    return client.get(path, headers={TOKEN_HEADER: _token(client)})


def _answer(response: httpx.Response) -> tuple:
    return response.status_code, response.content, dict(response.headers)


def _live(state: str):
    return lambda: {"demo-orders": LiveState(state, "r")}


def test_setting_defaults_on():
    assert load_settings({}).refuse_not_forwarded is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(word, True) for word in (*SWITCH_ON, "", " ")] + [(word, False) for word in SWITCH_OFF],
)
def test_setting_reads_switch_words(raw, expected):
    assert load_settings({"PORTDECK_REFUSE_NOT_FORWARDED": raw}).refuse_not_forwarded is expected


def test_setting_bad_value_is_one_line_error():
    with pytest.raises(SettingsError) as raised:
        load_settings({"PORTDECK_REFUSE_NOT_FORWARDED": "maybe"})
    message = str(raised.value)
    assert "\n" not in message
    assert message.startswith("PORTDECK_REFUSE_NOT_FORWARDED ")


def test_running_name_matches_supervisor_states():
    assert CATALOG_RUNNING == "running" and CATALOG_RUNNING in forward.LIVE_STATES


@pytest.mark.parametrize(
    ("live", "state", "reason"),
    [(_live(s), s, "r") for s in NOT_RUNNING] + [(dict, STATUS_NOT_STARTED, REASON_NOT_STARTED)],
)
def test_not_running_is_refused_on_both_routes(live, state, reason):
    client, calls = _setup(ON, live)
    expected = FORWARD_NOT_RUNNING.format(name="demo-orders", state=state, reason=reason)
    for path in ("/spec/demo-orders", "/proxy/demo-orders/items"):
        response = _get(client, path)
        assert response.status_code == FORWARD_NOT_RUNNING_STATUS
        assert response.text == expected
        assert "\n" not in response.text
    assert calls == []


def test_write_call_is_refused_when_failed():
    client, calls = _setup(ON, _live("failed"))
    response = client.post(
        "/proxy/demo-orders/items", headers={TOKEN_HEADER: _token(client), REQUEST_HEADER: "1"}
    )
    assert response.status_code == FORWARD_NOT_RUNNING_STATUS
    assert response.text == FORWARD_NOT_RUNNING.format(
        name="demo-orders", state="failed", reason="r"
    )
    assert calls == []


@pytest.mark.parametrize("path", ["/spec/demo-orders", "/proxy/demo-orders/items"])
def test_running_answers_as_when_off(path):
    on_client, on_calls = _setup(ON, _live("running"))
    off_client, _ = _setup(SETTINGS, _live("running"))
    assert _answer(_get(on_client, path)) == _answer(_get(off_client, path))
    assert len(on_calls) == 1


@pytest.mark.parametrize("path", ["/spec/demo-orders", "/proxy/demo-orders/items"])
def test_serve_without_live_is_unaffected(path):
    on_client, on_calls = _setup(ON, None)
    off_client, _ = _setup(SETTINGS, None)
    assert _answer(_get(on_client, path)) == _answer(_get(off_client, path))
    assert len(on_calls) == 1


@pytest.mark.parametrize("live", [_live(s) for s in forward.LIVE_STATES] + [dict, None])
@pytest.mark.parametrize("path", ["/spec/demo-orders", "/proxy/demo-orders/items"])
def test_off_is_inert(live, path):
    client, calls = _setup(SETTINGS, live)
    baseline, _ = _setup(SETTINGS, None)
    assert _answer(_get(client, path)) == _answer(_get(baseline, path))
    assert len(calls) == 1


def test_existing_refusals_keep_precedence():
    client, calls = _setup(ON, _live("failed"))
    token = _token(client)
    wrong = client.get("/proxy/demo-orders/items", headers={TOKEN_HEADER: "wrong"})
    assert (wrong.status_code, wrong.text) == (403, "refused: missing or wrong token")
    unknown = client.get("/proxy/unknown-svc/items", headers={TOKEN_HEADER: token})
    assert unknown.status_code == 404
    read_only = client.post(
        "/proxy/sample-billing/items", headers={TOKEN_HEADER: token, REQUEST_HEADER: "1"}
    )
    assert (read_only.status_code, read_only.text) == (405, "refused: sample-billing is read-only")
    denied_settings = dataclasses.replace(ON, context_deny=("invented-ctx-*",))
    denied_client, _ = _setup(denied_settings, _live("failed"))
    baseline, _ = _setup(dataclasses.replace(SETTINGS, context_deny=("invented-ctx-*",)), None)
    denied = _get(denied_client, "/proxy/demo-orders/items")
    assert denied.status_code == 403
    assert _answer(denied) == _answer(_get(baseline, "/proxy/demo-orders/items"))
    assert FORWARD_NOT_RUNNING_STATUS not in {
        wrong.status_code,
        unknown.status_code,
        read_only.status_code,
        denied.status_code,
    }
    assert calls == []


def test_page_does_not_retry_the_refusal():
    assert FORWARD_NOT_RUNNING_STATUS != 502
    assert (
        "      if (response.status !== 502) {\n"
        "        showReason(c, reason);\n"
        "        return null;\n"
        "      }\n"
    ) in PAGE


def test_local_document_is_refused_when_not_running(tmp_path):
    document = tmp_path / "openapi.json"
    document.write_bytes(UPSTREAM_BODY)
    services = (dataclasses.replace(SERVICES[0], openapi_file=document),)
    on_client, _ = _setup(ON, _live("stopped"), services)
    refused = _get(on_client, "/spec/demo-orders")
    assert refused.status_code == FORWARD_NOT_RUNNING_STATUS
    assert refused.text == FORWARD_NOT_RUNNING.format(
        name="demo-orders", state="stopped", reason="r"
    )
    off_client, _ = _setup(SETTINGS, _live("stopped"), services)
    served = _get(off_client, "/spec/demo-orders")
    assert served.status_code == 200
