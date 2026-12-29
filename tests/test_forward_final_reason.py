"""The fixed-wording status reason for a matched final forward error, through the one kubectl
fake in tests/conftest.py."""

import dataclasses
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.forward import MAX_ATTEMPTS, REASON_NOT_RUNNING, Stop, supervise
from portdeck.proxy import (
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SERVICE = Service(
    name="demo-orders",
    context="invented-ctx-east",
    namespace="invented-ns",
    target="svc/demo-orders",
    remote_port=8080,
    local_port=18091,
    openapi_path="/openapi.json",
    environment="invented-env",
    read_only=False,
)
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
ON = dataclasses.replace(SETTINGS, refuse_not_forwarded=True)

CASES = [
    (
        'error: context "invented-ctx-gone" does not exist',
        'failed: context "invented-ctx-gone" does not exist',
    ),
    (
        'Error from server (NotFound): services "demo-orders" not found',
        'failed: services "demo-orders" not found',
    ),
    (
        'Error from server (NotFound): deployments.apps "orders-backend" not found',
        'failed: deployments.apps "orders-backend" not found',
    ),
]


def _client(settings: Settings, live):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"ok")

    app = build_app((SERVICE,), settings, transport=httpx.MockTransport(record), live=live)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _run(kubectl, lines: list[str]):
    kubectl.respond(SERVICE.target, *[(lines, 1)] * MAX_ATTEMPTS)
    stop = Stop()
    reported: list[str] = []
    outcome = supervise(SERVICE, stop=stop, sleep=lambda _: None, report=reported.append)
    return stop, outcome, reported


def _status(stop: Stop) -> httpx.Response:
    client, _ = _client(SETTINGS, stop.live)
    return client.get("/status", headers={TOKEN_HEADER: _token(client)})


@pytest.mark.parametrize(("line", "expected"), CASES)
def test_a_matched_final_error_is_the_fixed_reason(kubectl, line, expected):
    """Fails if a matched final error does not stop at once with its fixed-wording reason."""
    stop, outcome, reported = _run(kubectl, [line])
    assert outcome.attempts == 1
    assert len(kubectl.calls) == 1
    assert _status(stop).json() == [{"name": "demo-orders", "state": "failed", "reason": expected}]
    assert reported == [f"demo-orders: {line}; not retrying"]
    assert outcome.detail == line


@pytest.mark.parametrize(("line", "expected"), CASES)
def test_the_refusal_line_carries_the_same_wording(kubectl, line, expected):
    """Fails if the forward-state refusal does not carry the same fixed wording."""
    stop, _, _ = _run(kubectl, [line])
    client, calls = _client(ON, stop.live)
    token = _token(client)
    for path in ("/spec/demo-orders", "/proxy/demo-orders/items"):
        response = client.get(path, headers={TOKEN_HEADER: token})
        assert response.status_code == FORWARD_NOT_RUNNING_STATUS
        assert response.text == FORWARD_NOT_RUNNING.format(
            name="demo-orders", state="failed", reason=expected
        )
    assert calls == []


def test_no_other_kubectl_text_reaches_the_report(kubectl):
    """Fails if any kubectl text or service detail beyond the parsed kind and name leaks."""
    lines = [
        "E1115 10:00:00.000000 1 portforward.go:1] dial tcp 10.0.0.1:443: invented-server-chatter",
        'Error from server (NotFound): services "demo-orders" not found',
    ]
    stop, _, _ = _run(kubectl, lines)
    response = _status(stop)
    assert response.json()[0]["reason"] == 'failed: services "demo-orders" not found'
    for forbidden in (
        "10.0.0.1",
        "invented-server-chatter",
        "portforward.go",
        "Error from server",
        "NotFound",
        "invented-ns",
        "invented-ctx-east",
        "svc/demo-orders",
        "18091",
        "8080",
        "invented-env",
    ):
        assert forbidden not in response.text


def test_a_context_name_appears_only_inside_its_wording(kubectl):
    """Fails if a missing context's name appears anywhere but inside its fixed wording."""
    stop, _, _ = _run(kubectl, ['error: context "invented-ctx-east" does not exist'])
    response = _status(stop)
    assert response.text.count("invented-ctx-east") == 1
    assert response.json()[0]["reason"] == 'failed: context "invented-ctx-east" does not exist'
    for forbidden in ("invented-ns", "svc/demo-orders", "error: context"):
        assert forbidden not in response.text


@pytest.mark.parametrize(
    "line",
    [
        'Error from server (NotFound): services "demo-orders" in namespace "invented-ns" not found',
        'error: context "invented-ctx-east" in "invented-ns" does not exist',
    ],
)
def test_a_name_spanning_extra_quoted_text_keeps_todays_reason(kubectl, line):
    """Fails if a parsed name holding a quote carries extra quoted text into the reason."""
    stop, outcome, reported = _run(kubectl, [line])
    assert outcome.attempts == 1
    assert reported == [f"demo-orders: {line}; not retrying"]
    response = _status(stop)
    assert response.json()[0]["reason"] == REASON_NOT_RUNNING
    assert "invented-ns" not in response.text


def test_the_page_writes_the_reason_as_text(kubectl):
    """Fails if the reason is altered as data or the page could render it as markup."""
    stop, _, _ = _run(
        kubectl, ['error: context "<b>invented</b>&amp;<script>x</script>" does not exist']
    )
    client, _ = _client(SETTINGS, stop.live)
    response = client.get("/status", headers={TOKEN_HEADER: _token(client)})
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()[0]["reason"] == (
        'failed: context "<b>invented</b>&amp;<script>x</script>" does not exist'
    )
    page = client.get("/").text
    assert "reasonSpan.replaceChildren(wordsSpan(entry.reason));" in page
    assert "wordsSpan(CATALOG_NOT_LOADED + reasons.get(c.slug))" in page
    assert "lines.get(" not in page
    assert "<b>invented</b>" not in page
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in page
