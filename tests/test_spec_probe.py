"""The probe route that asks one service's forward for its OpenAPI document, held in-process.

No socket is opened: the app runs under TestClient and upstream calls reach a mock transport
passed through build_app; kubectl is reached only through the one fake in tests/conftest.py.
"""

import asyncio
import dataclasses
import inspect
import json
import time
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, proxy
from portdeck.proxy import PROBE_PATHS, PROBE_ROUTE, PROBE_TIMEOUT, build_app
from portdeck.registry import Service
from portdeck.settings import Settings, SettingsError, load_settings

ROOT = Path(__file__).resolve().parent.parent

SERVICES = (
    Service(
        name="demo-orders",
        context="demo-cluster",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="demo-cluster",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "demo-orders", "version": "1"},
    "paths": {"/orders/{id}": {"get": {"responses": {"200": {"description": "ok"}}}}},
}
OFF = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
ON = dataclasses.replace(OFF, page_discovery=True)
MARKER = "invented-upstream-marker-7f3a"


def _setup(handler=None, settings: Settings = ON, services=SERVICES, spec_probe: bool = True):
    calls = []

    async def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if handler is None:
            return httpx.Response(404)
        answer = handler(request)
        return await answer if inspect.isawaitable(answer) else answer

    app = build_app(
        services, settings, transport=httpx.MockTransport(record), spec_probe=spec_probe
    )
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, name: str) -> httpx.Response:
    return client.post(
        f"/probe/{name}",
        headers={"x-portdeck-token": _token(client), "x-portdeck-request": "1"},
    )


def _by_path(answers: dict[str, httpx.Response]):
    def handler(request: httpx.Request) -> httpx.Response:
        return answers.get(request.url.path, httpx.Response(404))

    return handler


def test_page_discovery_defaults_on():
    """Fails if an absent PORTDECK_PAGE_DISCOVERY switches the probe off."""
    assert load_settings({}).page_discovery is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", True), (" ", True)]
    + [(word, True) for word in ("1", "true", "on", "yes")]
    + [(word, False) for word in ("0", "false", "off", "no")],
)
def test_switch_words_turn_page_discovery_on_or_off(raw, expected):
    """Fails if a blank or off word is on, or an on word is off."""
    assert load_settings({"PORTDECK_PAGE_DISCOVERY": raw}).page_discovery is expected


def test_a_bad_page_discovery_value_raises_one_line():
    """Fails if an unknown PORTDECK_PAGE_DISCOVERY value is accepted or its error spans lines."""
    with pytest.raises(SettingsError, match=r"^PORTDECK_PAGE_DISCOVERY") as caught:
        load_settings({"PORTDECK_PAGE_DISCOVERY": "maybe"})
    assert "\n" not in str(caught.value)


@pytest.mark.parametrize(("settings", "spec_probe"), [(OFF, True), (ON, False)])
def test_the_route_needs_both_the_setting_and_spec_probe(settings, spec_probe):
    """Fails if the route is served with only one of the setting and spec_probe on."""
    app = build_app(SERVICES, settings, spec_probe=spec_probe)
    assert PROBE_ROUTE not in [r.path for r in app.routes]


def test_the_route_is_served_with_the_setting_and_spec_probe_on():
    """Fails if the route is missing with the setting and spec_probe both on."""
    assert PROBE_ROUTE in [r.path for r in build_app(SERVICES, ON, spec_probe=True).routes]


def test_with_the_setting_off_a_post_is_an_unknown_route():
    """Fails if a probe is answered or sent upstream while the setting is off."""
    client, calls = _setup(_by_path({}), settings=OFF)
    assert _post(client, "demo-orders").status_code == 404
    assert calls == []


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in (
        "PORTDECK_CONTEXT_DENY",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_UP_DEFER_FORWARD",
    ):
        monkeypatch.delenv(name, raising=False)
    for name in ("PORTDECK_PAGE_FORWARD", "PORTDECK_PAGE_ADD_SERVICE", "PORTDECK_PAGE_DISCOVERY"):
        monkeypatch.setenv(name, "0")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_without_the_setting_serves_no_route(runs, kubectl):
    """Fails if `up` serves the route while PORTDECK_PAGE_DISCOVERY is off."""
    assert _run("up") == 0
    (up,) = runs
    assert PROBE_ROUTE not in [r.path for r in up.routes]
    assert kubectl.calls == []


def test_up_serves_the_route_and_serve_never_does(runs, kubectl, monkeypatch):
    """Fails if `up` does not serve the route with the setting set, or `serve` serves it."""
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "1")
    assert _run("up") == 0
    assert _run("serve") == 0
    up, serve = runs
    assert PROBE_ROUTE in [r.path for r in up.routes]
    assert PROBE_ROUTE not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def _json(document) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-type": "application/json"}, content=json.dumps(document).encode()
    )


def test_the_first_qualifying_path_answers_found():
    """Fails if a qualifying document is not found at its path with its title and version."""
    client, _ = _setup(_by_path({PROBE_PATHS[1]: _json(SPEC)}))
    response = _post(client, "demo-orders")
    assert response.json() == {
        "state": "found",
        "path": PROBE_PATHS[1],
        "title": "demo-orders",
        "version": "1",
    }
    assert response.headers["cache-control"] == "no-store"


def test_a_swagger_document_without_info_is_found():
    """Fails if a swagger document with no info is not found with title and version None."""
    client, _ = _setup(_by_path({PROBE_PATHS[0]: _json({"swagger": "2.0"})}))
    assert _post(client, "demo-orders").json() == {
        "state": "found",
        "path": PROBE_PATHS[0],
        "title": None,
        "version": None,
    }


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404),
        httpx.Response(200, json={"info": {"title": "demo-orders"}}),
        httpx.Response(200, content=b"not a json document"),
    ],
    ids=["404", "no-version", "non-json"],
)
def test_no_qualifying_answer_is_no_document(answer):
    """Fails if an answer that does not qualify ends the probe or is reported as found."""
    client, calls = _setup(lambda request: answer)
    assert _post(client, "demo-orders").json() == {"state": "no-document"}
    assert sorted(c.url.path for c in calls) == sorted(PROBE_PATHS)


def test_an_html_answer_is_a_web_page():
    """Fails if a 2xx HTML answer is not reported as web-page after every path is tried."""
    page = httpx.Response(
        200, headers={"content-type": "text/html; charset=utf-8"}, content=b"<html></html>"
    )
    client, calls = _setup(_by_path({PROBE_PATHS[2]: page}))
    assert _post(client, "demo-orders").json() == {"state": "web-page"}
    assert len(calls) == len(PROBE_PATHS)


def _raises(error: type[httpx.TransportError]):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("invented failure", request=request)

    return handler


@pytest.mark.parametrize("error", [httpx.RemoteProtocolError, httpx.ReadError])
def test_a_non_http_failure_is_not_http_at_once(error):
    """Fails if a transport failure other than a connect failure or a timeout is not not-http."""
    client, _ = _setup(_raises(error))
    assert _post(client, "demo-orders").json() == {"state": "not-http"}


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout])
def test_a_slow_answer_is_timed_out_at_once(error):
    """Fails if a connected request that times out is not timed-out."""
    client, _ = _setup(_raises(error))
    assert _post(client, "demo-orders").json() == {"state": "timed-out"}


def test_timed_out_is_its_own_probe_state():
    """Fails if timed-out is missing from PROBE_STATES or shares wording with another state."""
    assert proxy.PROBE_TIMED_OUT == "timed-out"
    assert proxy.PROBE_TIMED_OUT in proxy.PROBE_STATES
    assert proxy.PROBE_TIMED_OUT not in (proxy.PROBE_NOT_HTTP, proxy.PROBE_REFUSED)
    assert len(set(proxy.PROBE_STATES)) == len(proxy.PROBE_STATES)


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
def test_a_connect_failure_is_refused_at_once(error):
    """Fails if a connection nothing accepts is not refused."""
    client, _ = _setup(_raises(error))
    assert _post(client, "demo-orders").json() == {"state": "refused"}


@pytest.mark.parametrize(
    ("name", "settings"),
    [("invented-missing", ON), ("demo-orders", dataclasses.replace(ON, context_deny=("demo-*",)))],
    ids=["unknown", "denied"],
)
def test_an_unknown_or_denied_service_is_refused_with_no_upstream_call(name, settings):
    """Fails if an unknown or denied service is probed or answered with resolve()'s text."""
    client, calls = _setup(_by_path({PROBE_PATHS[0]: _json(SPEC)}), settings=settings)
    response = _post(client, name)
    assert response.status_code == 200
    assert response.text == json.dumps({"state": "refused"})
    assert calls == []


def test_a_missing_request_header_is_refused_by_the_shared_check():
    """Fails if the probe skips the shared custom-header check."""
    client, calls = _setup(_by_path({PROBE_PATHS[0]: _json(SPEC)}))
    response = client.post("/probe/demo-orders", headers={"x-portdeck-token": _token(client)})
    assert (response.status_code, response.text) == (
        403,
        "refused: missing x-portdeck-request header",
    )
    assert calls == []


def test_a_wrong_token_is_refused_by_the_shared_check():
    """Fails if the probe skips the shared token check."""
    client, calls = _setup(_by_path({PROBE_PATHS[0]: _json(SPEC)}))
    response = client.post(
        "/probe/demo-orders",
        headers={"x-portdeck-token": "invented-wrong-token", "x-portdeck-request": "1"},
    )
    assert (response.status_code, response.text) == (403, "refused: missing or wrong token")
    assert calls == []


def test_a_non_loopback_client_is_refused_by_the_shared_check():
    """Fails if the probe skips the shared loopback-client check."""
    client, calls = _setup(_by_path({PROBE_PATHS[0]: _json(SPEC)}))
    token = _token(client)
    remote = TestClient(client.app, base_url="http://127.0.0.1:9123", client=("10.0.0.5", 50000))
    response = remote.post(
        "/probe/demo-orders", headers={"x-portdeck-token": token, "x-portdeck-request": "1"}
    )
    assert (response.status_code, response.text) == (403, "refused: client is not loopback")
    assert calls == []


def test_a_read_only_service_is_probed():
    """Fails if a read-only service is refused, though the probe sends only GET."""
    client, calls = _setup(_by_path({PROBE_PATHS[0]: _json(SPEC)}))
    assert _post(client, "sample-billing").json()["state"] == "found"
    assert calls[0].url.port == 18081


def test_every_call_is_one_bare_get_to_the_forward():
    """Fails if a probe call is not a lone header-free GET to the forward at a probe path."""

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        return httpx.Response(404)

    client, calls = _setup(handler)
    assert _post(client, "demo-orders").json() == {"state": "no-document"}
    for call in calls:
        assert call.method == "GET"
        assert "x-portdeck-token" not in call.headers
        assert call.url.host == "127.0.0.1"
        assert call.url.port == SERVICES[0].local_port
        assert call.url.path in PROBE_PATHS
    assert sorted(c.url.path for c in calls) == sorted(PROBE_PATHS)


MARKED_DOCUMENT = {
    "openapi": "3.1.0",
    "info": {"title": "demo-orders", "version": "1", "description": MARKER},
    "paths": {f"/{MARKER}": {}},
}


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404, content=MARKER.encode()),
        httpx.Response(404, headers={"x-invented": MARKER}),
        httpx.Response(200, headers={"content-type": "text/html"}, content=MARKER.encode()),
        httpx.Response(200, json={"info": {"title": MARKER}}),
        httpx.Response(200, content=f"not json {MARKER}".encode()),
        httpx.Response(200, json=MARKED_DOCUMENT),
    ],
    ids=["404-body", "header", "html-body", "no-version-json", "non-json", "document"],
)
def test_no_answer_carries_upstream_text(answer):
    """Fails if upstream body or header text, beyond the found title and version, is echoed."""
    client, _ = _setup(lambda request: answer)
    response = _post(client, "demo-orders")
    assert response.status_code == 200
    assert MARKER not in response.text


def test_each_call_is_bounded_by_the_probe_timeout():
    """Fails if a probe call can wait longer than PROBE_TIMEOUT on any phase."""
    assert PROBE_TIMEOUT == 5.0
    client, calls = _setup(_by_path({}))
    _post(client, "demo-orders")
    assert calls[0].extensions["timeout"] == {
        "connect": 5.0,
        "read": 5.0,
        "write": 5.0,
        "pool": 5.0,
    }


def test_an_oversized_answer_is_read_at_most_one_byte_past_the_cap(monkeypatch):
    """Fails if the probe reads past SPEC_MAX_BYTES + 1 or qualifies an oversized answer."""
    limit = 16
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", limit)

    class Trickle(httpx.AsyncByteStream):
        def __init__(self):
            self.pulled = 0

        async def __aiter__(self):
            for _ in range(64):
                if self.pulled + 1 > limit + 1:
                    raise AssertionError("read past limit+1 bytes")
                self.pulled += 1
                yield b"x"

    fake = Trickle()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == PROBE_PATHS[0]:
            return httpx.Response(200, stream=fake)
        return httpx.Response(404)

    client, _ = _setup(handler)
    assert _post(client, "demo-orders").json() == {"state": "no-document"}
    assert fake.pulled == limit + 1


def test_the_page_is_unchanged_by_the_probe():
    """Fails if serving the probe route changes the page beyond its token."""
    on, _ = _setup(settings=ON, spec_probe=True)
    off, _ = _setup(settings=OFF, spec_probe=False)
    assert on.get("/").text.replace(_token(on), "") == off.get("/").text.replace(_token(off), "")


def test_the_docs_name_the_timed_out_state():
    """Fails if DESIGN.md keeps the old not-http fallback rule or does not name timed-out."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "A connected request that times out answers `timed-out`." in design
    assert "or that times out while connecting, answers `refused`" in design
    assert "Both end the probe at once." not in design


def test_the_docs_describe_the_probe_and_its_setting():
    """Fails if DESIGN.md, SETUP.md or .env.example do not describe the probe and its setting."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert (
        "Built: with `PORTDECK_PAGE_DISCOVERY` on, `portdeck up` serves `POST /probe/{service}`"
        in design
    )
    assert "planned, not yet built" not in design
    assert "`PORTDECK_PAGE_DISCOVERY`" in (ROOT / "docs" / "SETUP.md").read_text()
    lines = (ROOT / ".env.example").read_text().splitlines()
    assert lines[lines.index("# PORTDECK_PAGE_DISCOVERY=on") - 1].startswith("# ")


def test_the_probe_asks_every_path_in_the_fixed_order():
    """Fails if the probe does not ask the ten original paths in order, then the framework paths."""
    client, calls = _setup(lambda request: httpx.Response(404))
    assert _post(client, "demo-orders").json() == {"state": "no-document"}
    assert PROBE_PATHS == (
        "/openapi.json",
        "/docs/openapi.json",
        "/api/openapi.json",
        "/v3/api-docs",
        "/v2/api-docs",
        "/swagger.json",
        "/swagger/v1/swagger.json",
        "/api-docs",
        "/api-json",
        "/docs-json",
        "/openapi/v1.json",
        "/swagger/doc.json",
    )
    assert sorted(c.url.path for c in calls) == sorted(PROBE_PATHS)
    assert PROBE_PATHS[8:10] == ("/api-json", "/docs-json")
    assert PROBE_PATHS[10:] == ("/openapi/v1.json", "/swagger/doc.json")
    assert len(set(PROBE_PATHS)) == len(PROBE_PATHS)


def test_a_document_only_at_api_json_is_found():
    """Fails if a document served only at /api-json is not found there."""
    client, calls = _setup(_by_path({"/api-json": _json(SPEC)}))
    assert _post(client, "demo-orders").json() == {
        "state": "found",
        "path": "/api-json",
        "title": "demo-orders",
        "version": "1",
    }
    assert "/api-json" in [c.url.path for c in calls]


def test_a_document_only_at_docs_json_is_found():
    """Fails if a document served only at /docs-json is not found there."""
    client, calls = _setup(_by_path({"/docs-json": _json(SPEC)}))
    assert _post(client, "demo-orders").json() == {
        "state": "found",
        "path": "/docs-json",
        "title": "demo-orders",
        "version": "1",
    }
    assert "/docs-json" in [c.url.path for c in calls]
    assert len(calls) == len(PROBE_PATHS)


FRAMEWORK_PATHS = ("/openapi/v1.json", "/swagger/doc.json")


@pytest.mark.parametrize("path", FRAMEWORK_PATHS)
def test_a_document_only_at_a_framework_path_is_found(path):
    """Fails if a document served only at an added framework path is not found at that path."""
    client, calls = _setup(_by_path({path: _json(SPEC)}))
    assert _post(client, "demo-orders").json() == {
        "state": "found",
        "path": path,
        "title": "demo-orders",
        "version": "1",
    }
    assert len(calls) == len(PROBE_PATHS)


@pytest.mark.parametrize("path", FRAMEWORK_PATHS)
def test_an_original_path_beats_a_framework_path(path):
    """Fails if a framework path is reported when one of the original ten also has a document."""
    client, _ = _setup(_by_path({"/docs-json": _json(SPEC), path: _json(SPEC)}))
    assert _post(client, "demo-orders").json()["path"] == "/docs-json"


def test_framework_paths_follow_the_original_ten():
    """Fails if the added framework paths are not the tail of PROBE_PATHS after the ten."""
    assert PROBE_PATHS[10:] == FRAMEWORK_PATHS


def test_every_path_is_requested_before_any_answers():
    """Fails if a probe request waits for an earlier path's answer before it is sent."""
    started = []
    everyone = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        started.append(request.url.path)
        if len(started) == len(PROBE_PATHS):
            everyone.set()
        await asyncio.wait_for(everyone.wait(), 2.0)
        return httpx.Response(404)

    client, _ = _setup(handler)
    assert _post(client, "demo-orders").json() == {"state": "no-document"}
    assert sorted(started) == sorted(PROBE_PATHS)


MIXES = [
    {}, {2: "web-page"}, {0: "web-page", 3: "found"}, {1: "found", 2: "refused"},
    {1: "refused", 2: "found"}, {4: "timed-out", 6: "found"}, {5: "not-http", 7: "refused"},
    {0: "web-page", 9: "timed-out"}, {3: "web-page", 8: "found"}, {1: "not-http", 2: "found"},
    {i: "refused" for i in range(len(PROBE_PATHS))}, {9: "found"},
]
FAILURES = {
    "timed-out": httpx.ReadTimeout,
    "refused": httpx.ConnectError,
    "not-http": httpx.RemoteProtocolError,
}


def _in_order(mix: dict[int, str]) -> dict:
    """The reference answer: each path's kind evaluated one after another in PROBE_PATHS order."""
    web_page = False
    for index, path in enumerate(PROBE_PATHS):
        kind = mix.get(index, "miss")
        if kind == "miss":
            continue
        if kind == "web-page":
            web_page = True
            continue
        if kind == "found":
            return {"state": "found", "path": path, "title": "demo-orders", "version": "1"}
        return {"state": kind}
    return {"state": "web-page" if web_page else "no-document"}


@pytest.mark.parametrize("mix", MIXES)
def test_a_mix_answers_as_the_in_order_evaluation(mix):
    """Fails if completion order, not PROBE_PATHS order, decides the answer."""

    async def handler(request: httpx.Request) -> httpx.Response:
        index = PROBE_PATHS.index(request.url.path)
        await asyncio.sleep((len(PROBE_PATHS) - index) * 0.005)
        kind = mix.get(index, "miss")
        if kind in FAILURES:
            raise FAILURES[kind]("invented failure", request=request)
        if kind == "found":
            return _json(SPEC)
        if kind == "web-page":
            return httpx.Response(200, headers={"content-type": "text/html"})
        return httpx.Response(404)

    client, _ = _setup(handler)
    assert _post(client, "demo-orders").json() == _in_order(mix)


def _timed_post(client: TestClient) -> tuple[dict, float]:
    """The probe's answer and the seconds the POST alone took, the token fetched beforehand."""
    headers = {"x-portdeck-token": _token(client), "x-portdeck-request": "1"}
    start = time.monotonic()
    response = client.post("/probe/demo-orders", headers=headers)
    return response.json(), time.monotonic() - start


def test_the_probe_takes_about_the_slowest_attempt():
    """Fails if the probe takes the sum of its attempts rather than about the slowest one."""
    delay = 0.3

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(delay)
        return httpx.Response(404)

    client, _ = _setup(handler)
    answer, elapsed = _timed_post(client)
    assert answer == {"state": "no-document"}
    assert elapsed < delay + 1.0


def test_an_earlier_slow_path_still_decides_first():
    """Fails if a later path's quick document beats an earlier path's slower failure."""

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == PROBE_PATHS[0]:
            await asyncio.sleep(0.3)
            raise httpx.ConnectError("invented failure", request=request)
        if request.url.path == PROBE_PATHS[1]:
            return _json(SPEC)
        return httpx.Response(404)

    client, _ = _setup(handler)
    answer, elapsed = _timed_post(client)
    assert answer == {"state": "refused"}
    assert elapsed >= 0.3


def test_requests_after_the_answer_are_cancelled():
    """Fails if a request still unanswered once the answer is decided is waited for or left."""
    cancelled = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == PROBE_PATHS[0]:
            return _json(SPEC)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(request.url.path)
            raise
        return httpx.Response(404)

    client, _ = _setup(handler)
    answer, elapsed = _timed_post(client)
    assert (answer["state"], answer["path"]) == ("found", PROBE_PATHS[0])
    assert elapsed < 2.0
    assert len(cancelled) == len(PROBE_PATHS) - 1


def test_the_docs_describe_concurrent_probing():
    """Fails if DESIGN.md still describes one-at-a-time probing or not the in-order decision."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert (
        "all at once, and resolves them in that order: the earliest path in `PROBE_PATHS` that"
        " finds a document or fails decides the answer"
    ) in design
    assert (
        "Each of the three ends the probe once every earlier path has answered without deciding."
    ) in design
    assert "in order and one at a time" not in design
    assert "Each of the three ends the probe at once." not in design
