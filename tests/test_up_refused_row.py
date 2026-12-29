"""Under `up` with refusal on, a row whose forward is read and not running shows its forward
state in place of `load again`; under `serve`, or with refusal off, the page is unchanged.

Read as text; no browser. The app runs under TestClient on loopback, upstream calls reach a
mock transport, and the only kubectl is the conftest fake.
"""

import json
from pathlib import Path

import httpx
import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    CATALOG_RUNNING,
    CONTROL_SCRIPT,
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    GATE_START,
    PAGE,
    REASON_NOT_STARTED,
    REFUSED_ROW,
    REFUSED_ROW_AT,
    REFUSED_ROW_LINE,
    REFUSED_ROW_START,
    STATUS_NOT_STARTED,
    _gate,
    _refused_rows,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
REFUSING = Settings(port=9123, registry_path=Path("/nonexistent"))
PASS_THROUGH = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)
REFUSING_CONTROL = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
PASS_THROUGH_CONTROL = Settings(
    port=9123, registry_path=Path("/nonexistent"), page_forward=True, refuse_not_forwarded=False
)
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
)
LOAD_AGAIN_BRANCH = (
    "      documentCell.replaceChildren(\n"
    '        wordsSpan(CATALOG_NOT_LOADED + reasons.get(c.slug)), " ", againButton(c));\n'
)
START_CONTROL = 'data-action="start"'
SWITCHES = (
    "PORTDECK_CONTEXT_DENY",
    "PORTDECK_PAGE_FORWARD",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_DISCOVERY_CONTEXTS",
    "PORTDECK_REFUSE_NOT_FORWARDED",
)
PAGE_FORWARD = (lambda service: None, lambda service: None)


@pytest.fixture(autouse=True)
def fixed_token(monkeypatch):
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _serve(settings: Settings, **kwargs) -> str:
    return _client(build_app(SERVICES, settings, **kwargs)).get("/").text


def _up(settings: Settings, **kwargs) -> str:
    return _client(build_app(SERVICES, settings, live=dict, **kwargs)).get("/").text


def _tbody(page: str) -> str:
    catalog = page.split('<section id="portdeck-catalog">', 1)[1]
    return catalog.split("<tbody>", 1)[1].split("</tbody>", 1)[0]


def test_the_branch_anchor_occurs_once_in_the_page_only():
    assert PAGE.count(REFUSED_ROW_AT) == 1
    assert REFUSED_ROW_AT not in GATE_START
    assert REFUSED_ROW_AT not in CONTROL_SCRIPT


def test_up_with_refusal_on_is_the_gated_page_with_the_branch():
    serve = _serve(REFUSING)
    up = _up(REFUSING)
    assert up == _refused_rows(_gate(serve))
    assert up != _gate(serve)
    assert up.count(REFUSED_ROW) == 1
    assert REFUSED_ROW_AT + REFUSED_ROW + LOAD_AGAIN_BRANCH in up


def test_with_the_start_control_the_line_ends_with_the_start_prompt():
    up = _up(REFUSING_CONTROL, page_forward=PAGE_FORWARD)
    assert up == _refused_rows(_up(PASS_THROUGH_CONTROL, page_forward=PAGE_FORWARD))
    assert START_CONTROL in _tbody(up)
    assert "rows[i].querySelector('button[data-action=\"start\"]') !== null" in REFUSED_ROW
    assert json.dumps(REFUSED_ROW_LINE) + " + state\n" in REFUSED_ROW
    assert "(start ? " + json.dumps(REFUSED_ROW_START) + ' : "")' in REFUSED_ROW


def test_without_the_start_control_the_branch_has_no_control_to_find():
    up = _up(REFUSING)
    assert REFUSED_ROW in up
    assert "<button" not in _tbody(up)
    assert START_CONTROL not in up.replace(REFUSED_ROW, "")


def test_the_branch_offers_no_load_again_and_makes_no_request():
    for word in (
        "againButton",
        "loadAgain",
        "retryDocument",
        "loadDocument",
        "customFetch",
        "setTimeout",
        "append(",
    ):
        assert word not in REFUSED_ROW
    assert REFUSED_ROW.count("documentCell.replaceChildren(wordsSpan(") == 1
    assert REFUSED_ROW.endswith("return;\n      }\n")


def test_a_running_or_unread_row_keeps_load_again():
    assert "state !== undefined && state !== CATALOG_RUNNING" in REFUSED_ROW
    assert "forwardStates.get(c.slug)" in REFUSED_ROW
    assert CATALOG_RUNNING == "running"
    up = _up(REFUSING)
    assert up.count(LOAD_AGAIN_BRANCH) == 1
    assert up.index(REFUSED_ROW) < up.index(LOAD_AGAIN_BRANCH)


@pytest.mark.parametrize(
    ("settings", "kwargs"),
    [
        (REFUSING, {}),
        (REFUSING_CONTROL, {"page_forward": PAGE_FORWARD}),
        (PASS_THROUGH, {}),
    ],
)
def test_the_serve_page_carries_none_of_the_branch(settings, kwargs):
    serve = _serve(settings, **kwargs)
    assert REFUSED_ROW not in serve
    assert json.dumps(REFUSED_ROW_LINE) not in serve
    assert json.dumps(REFUSED_ROW_START) not in serve


@pytest.mark.parametrize(
    ("settings", "kwargs"),
    [
        (PASS_THROUGH, {}),
        (PASS_THROUGH_CONTROL, {"page_forward": PAGE_FORWARD}),
    ],
)
def test_up_with_refusal_off_carries_none_of_the_branch(settings, kwargs):
    up = _up(settings, **kwargs)
    assert REFUSED_ROW not in up
    assert json.dumps(REFUSED_ROW_LINE) not in up
    assert json.dumps(REFUSED_ROW_START) not in up
    if settings is PASS_THROUGH:
        assert up == _gate(_serve(PASS_THROUGH))


@pytest.mark.parametrize("path", ["/spec/demo-orders", "/proxy/demo-orders/items"])
def test_the_routes_refusal_line_is_unchanged(path):
    assert FORWARD_NOT_RUNNING == "refused: forward for {name} is {state}: {reason}"
    assert FORWARD_NOT_RUNNING_STATUS == 409
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    app = build_app(SERVICES, REFUSING, transport=httpx.MockTransport(record), live=dict)
    response = _client(app).get(path, headers={"x-portdeck-token": FIXED_TOKEN})
    assert response.status_code == 409
    first = response.text.splitlines()[0]
    assert first == f"refused: forward for demo-orders is {STATUS_NOT_STARTED}: {REASON_NOT_STARTED}"
    assert calls == []


def test_the_cli_up_page_is_the_serve_page_gated_with_the_branch(tmp_path, monkeypatch, kubectl):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    pages = []

    def runner(app, host, port):
        pages.append(_client(app).get("/").text)

    def up_runner(app, host, port):
        runner(app, host, port)
        raise KeyboardInterrupt

    for command, run_server in (("serve", runner), ("up", up_runner)):
        monkeypatch.setattr(cli, "_run_server", run_server)
        with pytest.raises(SystemExit) as caught:
            cli.main([command])
        assert caught.value.code == 0
    serve, up = pages
    assert REFUSED_ROW not in serve
    assert up == with_contexts(_refused_rows(_gate(serve)))
    assert kubectl.calls == []


def test_the_design_names_the_exception():
    root = Path(__file__).resolve().parents[1]
    text = " ".join((root / "docs" / "DESIGN.md").read_text().split())
    assert "the one exception to `up` serving the `serve` page with only that gate" in text
    assert "`not loaded: forward is <state>`" in text
    assert "`; press start`" in text
    assert "A row whose forward is `running` keeps `load again`." in text
