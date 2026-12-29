"""The not-forwarded refusal is on when its setting is blank or absent, and off words turn it off."""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.forward import LiveState
from portdeck.proxy import (
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import SWITCH_OFF, Settings, load_settings

ROOT = Path(__file__).resolve().parents[1]
KEY = "PORTDECK_REFUSE_NOT_FORWARDED"
PATHS = ("/spec/demo-orders", "/proxy/demo-orders/items")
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
)
UPSTREAM_BODY = b'{"openapi":"3.0.0","paths":{}}'
PASS_THROUGH = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)


def _setup(settings: Settings, live):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, headers={"x-upstream": "1"}, content=UPSTREAM_BODY)

    app = build_app(SERVICES, settings, transport=httpx.MockTransport(record), live=live)
    return TestClient(
        app, base_url=f"http://127.0.0.1:{settings.port}", client=("127.0.0.1", 50000)
    ), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _get(client: TestClient, path: str) -> httpx.Response:
    return client.get(path, headers={TOKEN_HEADER: _token(client)})


def _answer(response: httpx.Response) -> tuple:
    return response.status_code, response.content, dict(response.headers)


def FAILED():
    return {"demo-orders": LiveState("failed", "r")}


def _assert_refused(client: TestClient, calls: list, state: str, reason: str) -> None:
    expected = FORWARD_NOT_RUNNING.format(name="demo-orders", state=state, reason=reason)
    for path in PATHS:
        response = _get(client, path)
        assert response.status_code == FORWARD_NOT_RUNNING_STATUS
        assert response.text == expected
    assert calls == []


@pytest.mark.parametrize(
    ("live", "state", "reason"),
    [(FAILED, "failed", "r"), (dict, STATUS_NOT_STARTED, REASON_NOT_STARTED)],
)
def test_absent_setting_refuses_both_routes_under_up(live, state, reason):
    client, calls = _setup(load_settings({}), live)
    _assert_refused(client, calls, state, reason)


@pytest.mark.parametrize("raw", ["", " ", "\t"])
def test_blank_setting_refuses_both_routes_under_up(raw):
    client, calls = _setup(load_settings({KEY: raw}), FAILED)
    _assert_refused(client, calls, "failed", "r")


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("word", SWITCH_OFF)
def test_each_off_word_restores_pass_through(word, path):
    client, calls = _setup(load_settings({KEY: word}), FAILED)
    baseline, _ = _setup(PASS_THROUGH, None)
    response = _get(client, path)
    assert _answer(response) == _answer(_get(baseline, path))
    assert response.status_code == 200
    assert len(calls) == 1


@pytest.mark.parametrize("path", PATHS)
def test_serve_is_the_same_for_blank_absent_and_off(path):
    envs = [{}, {KEY: ""}, {KEY: " "}] + [{KEY: w} for w in SWITCH_OFF]
    baseline, _ = _setup(PASS_THROUGH, None)
    expected = _answer(_get(baseline, path))
    for env in envs:
        client, calls = _setup(load_settings(env), None)
        assert _answer(_get(client, path)) == expected
        assert len(calls) == 1


def test_other_switches_blank_defaults():
    others = (
        "PORTDECK_PAGE_FORWARD",
        "PORTDECK_PAGE_ADD_SERVICE",
        "PORTDECK_UP_DEFER_FORWARD",
        "PORTDECK_PAGE_DISCOVERY",
        "PORTDECK_UP_END_LEFTOVERS",
    )
    for env in ({}, {k: "" for k in others}):
        s = load_settings(env)
        assert (
            s.page_forward,
            s.page_add_service,
            s.up_defer_forward,
            s.page_discovery,
            s.up_end_leftovers,
        ) == (True, True, True, True, True)


def test_template_says_blank_means_on():
    lines = (ROOT / ".env.example").read_text().splitlines()
    i = lines.index(f"# {KEY}=on")
    comment = []
    j = i - 1
    while j >= 0 and lines[j].startswith("# "):
        comment.insert(0, lines[j][2:])
        j -= 1
    assert "Blank means on" in " ".join(comment)
    assert " #" not in lines[i]
    assert load_settings({KEY: lines[i].partition("=")[2]}).refuse_not_forwarded is True


def test_setup_says_default_blank_on():
    setup = (ROOT / "docs" / "SETUP.md").read_text()
    entry = setup.split(f"- `{KEY}`:", 1)[1].split("\n- ", 1)[0]
    assert "Default blank: on" in " ".join(entry.split())
