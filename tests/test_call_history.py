"""The calls the relay sent, kept per service in memory only: what is kept, what is never kept,
the two caps, and when a service's calls go away.

In-process only, invented names only, every file under tmp_path. Upstream answers come from an
httpx.MockTransport; kubectl and ports are reached only through the fakes in tests/conftest.py.
"""

import dataclasses
import os
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.call_history import CALL_BODY_MAX, CALL_HISTORY_MAX, Call
from portdeck.proxy import (
    REFUSED_HEADER,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

DESIGN = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
HEADER = "X-Demo-Auth"
VARIABLE = "DEMO_ORDERS_AUTH"
ORDERS = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 47311\n"
    "localPort = 47312\n"
    'environment = "dev"\n'
    "readOnly = false\n"
)
ORDERS_READ_ONLY = ORDERS.replace("readOnly = false", "readOnly = true")
ORDERS_DEFAULT_HEADER = ORDERS + f'defaultHeader = "{HEADER}"\ndefaultHeaderEnv = "{VARIABLE}"\n'
LEDGER = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "http://ledger.example.test:8081/base"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
BOTH = ORDERS + "\n" + LEDGER


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(text)
    return path


def _app(path: Path, answer=None, **extra):
    """The app over one services file, and the upstream requests it sent."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201) if answer is None else answer(request)

    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path),
        transport=httpx.MockTransport(handler),
        **extra,
    )
    return app, seen


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _headers(client: TestClient) -> dict[str, str]:
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return {TOKEN_HEADER: token, "x-portdeck-request": "1"}


@pytest.mark.parametrize(
    ("name", "sent_path"),
    [("demo-orders", b"/a%2Fb?q=x%20y"), ("demo-ledger", b"/base/a%2Fb?q=x%20y")],
    ids=["kubernetes", "address"],
)
def test_a_sent_call_is_kept_as_it_was_sent(tmp_path, name, sent_path):
    """Fails if a relayed call is not kept once as sent, or if keeping it changes what is sent."""
    app, seen = _app(_write(tmp_path, BOTH))
    client = _client(app)
    body = b'{"item": "invented"}'
    answer = client.post(f"/proxy/{name}/a%2Fb?q=x%20y", headers=_headers(client), content=body)
    assert answer.status_code == 201
    assert app.state.call_history.calls(name) == (
        Call(
            method="POST",
            path="/a%2Fb",
            query="q=x%20y",
            body=body,
            body_cut=False,
            status=201,
            answered=True,
        ),
    )
    (request,) = seen
    assert request.method == "POST"
    assert request.url.raw_path == sent_path
    assert request.content == body


def test_each_service_keeps_only_its_own_calls_in_order(tmp_path):
    """Fails if a call lands in another service's history or the order is lost."""
    app, _ = _app(_write(tmp_path, BOTH))
    client = _client(app)
    headers = _headers(client)
    for number in range(3):
        for name in ("demo-orders", "demo-ledger"):
            assert client.get(f"/proxy/{name}/{name}/{number}", headers=headers).status_code == 201
    for name in ("demo-orders", "demo-ledger"):
        kept = [call.path for call in app.state.call_history.calls(name)]
        assert kept == [f"/{name}/{number}" for number in range(3)]


def test_no_header_is_kept(tmp_path, monkeypatch):
    """Fails if a default or typed header's name or value is kept, or if Call gains a field."""
    default_value = "Bearer invented-default-5b1c"
    typed_name, typed_value = "X-Demo-Typed", "invented-typed-9e2d"
    monkeypatch.setenv(VARIABLE, default_value)
    app, seen = _app(_write(tmp_path, ORDERS_DEFAULT_HEADER))
    client = _client(app)
    answer = client.post(
        "/proxy/demo-orders/items",
        headers={**_headers(client), typed_name: typed_value},
        content=b"invented body",
    )
    assert answer.status_code == 201
    (request,) = seen
    assert request.headers[HEADER] == default_value
    assert request.headers[typed_name] == typed_value
    (entry,) = app.state.call_history.calls("demo-orders")
    kept = str(dataclasses.asdict(entry)).lower()
    for text in (default_value, typed_value, HEADER, typed_name):
        assert text.lower() not in kept
    assert {field.name for field in dataclasses.fields(entry)} == {
        "method", "path", "query", "body", "body_cut", "status", "answered",
    }


def test_only_the_newest_calls_are_kept(tmp_path):
    """Fails if a service keeps more than CALL_HISTORY_MAX calls or drops any but the oldest."""
    app, _ = _app(_write(tmp_path, ORDERS))
    client = _client(app)
    headers = _headers(client)
    for number in range(CALL_HISTORY_MAX + 3):
        client.get(f"/proxy/demo-orders/{number}", headers=headers)
    kept = app.state.call_history.calls("demo-orders")
    assert len(kept) == CALL_HISTORY_MAX
    assert kept[0].path == "/3"
    assert kept[-1].path == f"/{CALL_HISTORY_MAX + 2}"


@pytest.mark.parametrize(("extra", "cut"), [(1, True), (0, False)], ids=["over", "exact"])
def test_a_long_body_is_cut_only_in_the_history(tmp_path, extra, cut):
    """Fails if a kept body passes CALL_BODY_MAX, is marked wrongly, or is sent on cut."""
    app, seen = _app(_write(tmp_path, ORDERS))
    client = _client(app)
    body = b"\xff" * (CALL_BODY_MAX - 1) + b"\xfe" + b"\xfd" * extra
    client.post("/proxy/demo-orders/items", headers=_headers(client), content=body)
    (entry,) = app.state.call_history.calls("demo-orders")
    assert entry.body == body[:CALL_BODY_MAX]
    assert entry.body_cut is cut
    assert seen[0].content == body


def test_nothing_is_written_to_a_file_or_a_log(tmp_path, monkeypatch):
    """Fails if a call writes a file, or its query or body reaches the log or the entry's repr."""

    def files() -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    query, body = "invented-query-3c8f", "invented-body-6a4e"
    lines: list[str] = []
    services = _write(tmp_path, ORDERS)
    monkeypatch.chdir(tmp_path)
    before = files()
    app, _ = _app(services, request_log=lines.append)
    client = _client(app)
    client.post(f"/proxy/demo-orders/items?q={query}", headers=_headers(client), content=body)
    (entry,) = app.state.call_history.calls("demo-orders")
    assert entry.query == f"q={query}"
    assert entry.body == body.encode()
    assert files() == before
    assert any("/proxy/demo-orders" in line for line in lines)
    for text in (query, body):
        assert text not in "\n".join(lines)
        assert text not in repr(entry)


def test_a_new_app_starts_empty(tmp_path):
    """Fails if a call kept by one app is seen in the next one."""
    path = _write(tmp_path, BOTH)
    first, _ = _app(path)
    client = _client(first)
    client.get("/proxy/demo-orders/items", headers=_headers(client))
    assert len(first.state.call_history.calls("demo-orders")) == 1
    second, _ = _app(path)
    for name in ("demo-orders", "demo-ledger"):
        assert second.state.call_history.calls(name) == ()


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("invented refusal", request=request)


@pytest.mark.parametrize(
    ("answer", "answered"),
    [(_unreachable, False), (lambda request: httpx.Response(502), True)],
    ids=["no-answer", "upstream-502"],
)
def test_a_502_says_whether_the_service_answered(tmp_path, answer, answered):
    """Fails if portdeck's own 502 and the service's own 502 cannot be told apart."""
    app, _ = _app(_write(tmp_path, ORDERS), answer)
    client = _client(app)
    got = client.get("/proxy/demo-orders/items", headers=_headers(client))
    assert got.status_code == 502
    (entry,) = app.state.call_history.calls("demo-orders")
    assert (entry.status, entry.answered) == (502, answered)


@pytest.mark.parametrize(
    ("services", "changed"),
    [(ORDERS, {TOKEN_HEADER: "invented-wrong-token"}), (ORDERS_READ_ONLY, {})],
    ids=["wrong-token", "read-only"],
)
def test_a_refused_call_is_not_kept(tmp_path, services, changed):
    """Fails if a call refused before sending is kept or sent."""
    app, seen = _app(_write(tmp_path, services))
    client = _client(app)
    headers = {**_headers(client), **changed}
    answer = client.post("/proxy/demo-orders/items", headers=headers, content=b"x")
    assert 400 <= answer.status_code < 500
    assert seen == []
    assert app.state.call_history.calls("demo-orders") == ()


def test_a_service_removed_from_the_page_loses_its_calls(tmp_path):
    """Fails if a removed service's calls stay, or the other service's calls go with them."""
    path = _write(tmp_path, BOTH)
    app, _ = _app(path, services_file=path)
    client = _client(app)
    headers = _headers(client)
    history = app.state.call_history
    for name in ("demo-orders", "demo-ledger"):
        client.get(f"/proxy/{name}/items", headers=headers)
        assert len(history.calls(name)) == 1
    kept = history.calls("demo-ledger")
    chosen = {"name": "demo-orders"}
    preview = client.post(REMOVE_PREVIEW_PATH, headers=headers, json=chosen)
    assert preview.status_code == 200
    proof = preview.json()["proof"]
    applied = client.post(REMOVE_APPLY_PATH, headers=headers, json={**chosen, "proof": proof})
    assert applied.status_code == 200
    assert history.calls("demo-orders") == ()
    assert history.calls("demo-ledger") == kept


def test_a_service_removed_while_its_call_runs_keeps_nothing(tmp_path):
    """Fails if a call that ends after its service left the app is kept or loses its answer."""
    path = _write(tmp_path, BOTH)
    dropped = []

    def answer(request: httpx.Request) -> httpx.Response:
        path.write_text(LEDGER)
        assert client.get("/").status_code == 200
        return httpx.Response(201, content=b"done")

    app, _ = _app(path, answer, services_file=path, drop_removed=dropped.append)
    client = _client(app)
    got = client.get("/proxy/demo-orders/items", headers=_headers(client))
    assert (got.status_code, got.content) == (201, b"done")
    assert [service.name for service in dropped] == ["demo-orders"]
    assert app.state.call_history.calls("demo-orders") == ()


def test_the_listing_answers_one_services_calls_newest_first(tmp_path):
    """Fails if the listing's order, fields or service is wrong, or if reading changes anything."""

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204 if request.method == "DELETE" else 201)

    app, seen = _app(_write(tmp_path, BOTH), answer)
    client = _client(app)
    headers = _headers(client)
    client.post(
        "/proxy/demo-orders/a%2Fb?q=x%20y&q=1", headers=headers, content="caf\u00e9".encode()
    )
    client.get("/proxy/demo-ledger/ledger-only", headers=headers)
    client.delete("/proxy/demo-orders/items/2", headers=headers)
    history = app.state.call_history
    saved = {name: history.calls(name) for name in ("demo-orders", "demo-ledger")}
    for _ in range(2):
        got = client.get("/calls/demo-orders", headers=headers)
        assert got.status_code == 200
        assert got.headers["content-type"] == "application/json"
        assert got.headers["cache-control"] == "no-store"
        assert got.json() == [
            {
                "method": "DELETE", "path": "/items/2", "query": "", "body": "", "exact": True,
                "status": 204, "answered": True,
            },
            {
                "method": "POST", "path": "/a%2Fb", "query": "q=x%20y&q=1", "body": "caf\u00e9",
                "exact": True, "status": 201, "answered": True,
            },
        ]
    assert {name: history.calls(name) for name in saved} == saved
    assert len(seen) == 3


def test_the_listing_of_a_service_with_no_calls_is_empty(tmp_path):
    """Fails if a service with no kept calls answers anything but an empty list."""
    app, _ = _app(_write(tmp_path, ORDERS))
    client = _client(app)
    got = client.get("/calls/demo-orders", headers=_headers(client))
    assert (got.status_code, got.json()) == (200, [])


def test_the_listing_refuses_as_a_proxied_call_does(tmp_path):
    """Fails if the listing skips a check a proxied call passes or refuses in other words."""
    app, seen = _app(_write(tmp_path, ORDERS))
    client = _client(app)
    for name, headers, status, line in (
        ("demo-nowhere", _headers(client), 404, "unknown service: demo-nowhere"),
        ("demo-orders", {}, 403, "refused: missing or wrong token"),
    ):
        for path in (f"/calls/{name}", f"/proxy/{name}/items"):
            got = client.get(path, headers=headers)
            assert (got.status_code, got.text) == (status, line)
    assert seen == []


def test_the_listing_carries_no_header_or_response_body(tmp_path, monkeypatch):
    """Fails if a header's name or value, the default header's included, or the response body of
    a kept call is in the listing."""
    default, typed = "invented-default-7c2e", "invented-typed-1f6b"
    returned, answered = "invented-returned-4d7a", "invented-answer-5b8f"
    monkeypatch.setenv(VARIABLE, default)
    app, seen = _app(
        _write(tmp_path, ORDERS_DEFAULT_HEADER),
        lambda request: httpx.Response(
            201, headers={"X-Demo-Returned": returned}, text=answered
        ),
    )
    client = _client(app)
    headers = _headers(client)
    sent = client.post(
        "/proxy/demo-orders/items", headers={**headers, "X-Demo-Typed": typed}, content=b"{}"
    )
    assert (sent.headers["X-Demo-Returned"], sent.text) == (returned, answered)
    assert (seen[0].headers[HEADER], seen[0].headers["X-Demo-Typed"]) == (default, typed)
    answer = client.get("/calls/demo-orders", headers=headers)
    assert len(answer.json()) == 1
    for text in (
        HEADER, VARIABLE, default, "X-Demo-Typed", typed, "X-Demo-Returned", returned, answered,
    ):
        assert text.lower() not in answer.text.lower()


@pytest.mark.parametrize(
    ("body", "exact"),
    [
        (b"x" * CALL_BODY_MAX, True),
        (b"x" * (CALL_BODY_MAX + 1), False),
        (b"\xff\xfe", False),
        ("\ufffd".encode(), True),
    ],
    ids=["at-the-cap", "cut", "not-utf-8", "replacement-character"],
)
def test_exact_says_whether_the_listed_body_is_the_one_sent(tmp_path, body, exact):
    """Fails if a cut or non-UTF-8 body is called exact, or a whole one is not."""
    app, seen = _app(_write(tmp_path, ORDERS))
    client = _client(app)
    headers = _headers(client)
    client.post("/proxy/demo-orders/items", headers=headers, content=body)
    (entry,) = client.get("/calls/demo-orders", headers=headers).json()
    assert seen[0].content == body
    assert entry["exact"] is exact
    assert (entry["body"].encode() == body) is exact


def test_only_portdecks_own_refusal_carries_the_mark(tmp_path):
    """Fails if a refusal lacks its mark, or a service's answer can carry it."""
    app, seen = _app(
        _write(tmp_path, ORDERS),
        lambda request: httpx.Response(403, headers={REFUSED_HEADER: "1"}, text="invented"),
    )
    client = _client(app)
    headers = _headers(client)
    refused = client.get("/proxy/demo-nowhere/items", headers=headers)
    assert (refused.status_code, refused.headers[REFUSED_HEADER]) == (404, "1")
    answered = client.get("/proxy/demo-orders/items", headers=headers)
    assert (answered.status_code, answered.text) == (403, "invented")
    assert seen[0].url.path == "/items"
    assert REFUSED_HEADER not in answered.headers


@pytest.mark.parametrize("command", ["up", "serve"])
def test_both_commands_serve_the_listing(tmp_path, monkeypatch, command):
    """Fails if either command's app does not serve the listing with no setting given."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(_write(tmp_path, LEDGER)))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    with pytest.raises(SystemExit) as stopped:
        cli.main([command])
    assert stopped.value.code == 0
    (app,) = recorded
    app.state.call_history.record("demo-ledger", "GET", "/items", "", b"", 200, True)
    client = _client(app)
    got = client.get("/calls/demo-ledger", headers=_headers(client))
    assert got.status_code == 200
    assert got.json() == [
        {
            "method": "GET", "path": "/items", "query": "", "body": "", "exact": True,
            "status": 200, "answered": True,
        }
    ]


def test_the_design_names_both_caps():
    """Fails if docs/DESIGN.md does not state both caps with their current values."""
    text = " ".join(DESIGN.read_text(encoding="utf-8").split())
    assert f"`CALL_HISTORY_MAX` ({CALL_HISTORY_MAX})" in text
    assert f"`CALL_BODY_MAX` ({CALL_BODY_MAX} bytes)" in text
