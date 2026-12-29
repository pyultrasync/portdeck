"""POST /services/remove/preview and /services/remove/apply: one named entry's outgoing text and
its guarded cut from the page, and the removed service leaving the running app at once.

In-process only, invented names only, every file under tmp_path. Upstream answers come from an
httpx.MockTransport that records every request, and kubectl is reached only through the one fake
in tests/conftest.py; no cluster, network or browser is reached.
"""

import hashlib
import os
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, services_rewrite
from portdeck.forward import LiveState
from portdeck.proxy import (
    METHOD_REFUSAL,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    TOKEN_HEADER,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

SERVICES_TOML = (
    "# invented services for the remove route tests\n"
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 47311\n"
    "localPort = 47312\n"
    'environment = "dev"\n'
    "readOnly = true\n"
    "\n"
    "[[services]]\n"
    'name = "demo-denied"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-denied"\n'
    "remotePort = 47321\n"
    "localPort = 47322\n"
    'environment = "dev"\n'
    "readOnly = true\n"
    "\n"
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "http://ledger.example.test:8081/base"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
PATHS = [REMOVE_PREVIEW_PATH, REMOVE_APPLY_PATH]
ROW = '<td data-col="service" title="'
ALL_RUNNING = {
    "demo-orders": LiveState("running", "r"),
    "demo-denied": LiveState("running", "r"),
    "demo-ledger": LiveState("running", "r"),
}


def _client(app, host="127.0.0.1") -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=(host, 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _recorder():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(599)

    return seen, httpx.MockTransport(handler)


def _setup(tmp_path: Path, given_file=True, text=SERVICES_TOML, extra=None, **changes):
    folder = tmp_path / "cfg"
    folder.mkdir()
    path = folder / "services.toml"
    path.write_text(text)
    seen, transport = _recorder()
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path, **changes),
        transport=transport,
        services_file=path if given_file else None,
        **(extra or {}),
    )
    client = _client(app)
    return client, _token(client), path, seen


def _headers(token: str) -> dict[str, str]:
    return {TOKEN_HEADER: token, "x-portdeck-request": "1"}


def _post(client: TestClient, route: str, token: str, body: dict):
    return client.post(route, headers=_headers(token), json=body)


def _state(path: Path):
    return path.read_bytes(), sorted(os.listdir(path.parent))


def _file_proof(path: Path) -> str:
    """A proof whose file part matches the file now, so apply reaches the core's own check."""
    return hashlib.sha256(path.read_bytes()).hexdigest() + ":0"


def _previewed(client: TestClient, token: str, name: str) -> str:
    answer = _post(client, REMOVE_PREVIEW_PATH, token, {"name": name})
    assert answer.status_code == 200
    return answer.json()["proof"]


def _removed(client: TestClient, token: str, name: str):
    proof = _previewed(client, token, name)
    return _post(client, REMOVE_APPLY_PATH, token, {"name": name, "proof": proof})


def _names(client: TestClient, token: str) -> list[str]:
    return [e["name"] for e in client.get("/status", headers=_headers(token)).json()]


def test_preview_answers_the_entry_and_its_proof(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    before = _state(path)
    answer = _post(client, REMOVE_PREVIEW_PATH, token, {"name": "demo-orders"})
    shown = services_rewrite.preview(
        path.read_bytes(), path, services_rewrite.Cut("demo-orders")
    )
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-type"] == "application/json"
    assert answer.json() == {"entry": shown.text, "proof": shown.proof}
    assert _state(path) == before


def test_apply_cuts_only_the_entry_and_saves_a_copy(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    old = path.read_bytes()
    data = services_rewrite.preview(old, path, services_rewrite.Cut("demo-orders")).data
    answer = _removed(client, token, "demo-orders")
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.json() == {"name": "demo-orders", "saved": "services.toml.1.bak"}
    assert path.read_bytes() == data
    assert (path.parent / "services.toml.1.bak").read_bytes() == old


CHECKS = ["remote-client", "host", "typed-visit", "cross-site", "no-request-header", "no-token",
          "wrong-token"]


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("case", CHECKS)
def test_request_checks_refuse_both_routes(tmp_path, kubectl, case, route):
    loopback, token, path, _ = _setup(tmp_path)
    proof = _previewed(loopback, token, "demo-orders")
    before = _state(path)
    headers = _headers(token)
    client = loopback
    if case == "remote-client":
        client = _client(loopback.app, host="192.0.2.10")
    elif case == "host":
        headers["host"] = "evil.example:9123"
    elif case == "typed-visit":
        headers["sec-fetch-site"] = "none"
    elif case == "cross-site":
        headers["sec-fetch-site"] = "cross-site"
    elif case == "no-request-header":
        del headers["x-portdeck-request"]
    elif case == "no-token":
        del headers[TOKEN_HEADER]
    elif case == "wrong-token":
        headers[TOKEN_HEADER] = "invented-wrong-token"
    answer = client.post(route, headers=headers, json={"name": "demo-orders", "proof": proof})
    assert answer.status_code != 200
    assert _state(path) == before
    assert kubectl.calls == []
    assert "demo-orders" in _names(loopback, token)


def _unknown(client, token, path):
    return {"name": "invented-missing", "proof": _file_proof(path)}


def _changed_file(client, token, path):
    proof = _previewed(client, token, "demo-orders")
    with path.open("a") as file:
        file.write("# changed\n")
    return {"name": "demo-orders", "proof": proof}


def _wrong_proof(client, token, path):
    return {"name": "demo-orders", "proof": _previewed(client, token, "demo-denied")}


CORE_REFUSALS = {
    "unknown": (_unknown, 404, True),
    "changed": (_changed_file, 409, False),
    "proof": (_wrong_proof, 409, False),
}


@pytest.mark.parametrize("reason", sorted(CORE_REFUSALS))
def test_core_refusals_write_nothing_and_name_one_reason(tmp_path, reason):
    client, token, path, _ = _setup(tmp_path)
    make, status, at_preview = CORE_REFUSALS[reason]
    body = make(client, token, path)
    before = _state(path)
    routes = PATHS if at_preview else [REMOVE_APPLY_PATH]
    for route in routes:
        answer = _post(client, route, token, body)
        assert answer.status_code == status
        assert answer.text.startswith(f"refused: {reason}: ")
        assert len(answer.text.splitlines()) == 1
        assert _state(path) == before
        assert "demo-orders" in _names(client, token)


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize(
    "body",
    [b"not json", b'["demo-orders"]', b'{"name": 7}', b"{}"],
    ids=["non-json", "list", "name-number", "no-name"],
)
def test_a_malformed_body_is_refused_as_invalid(tmp_path, route, body):
    client, token, path, _ = _setup(tmp_path)
    before = _state(path)
    answer = client.post(route, headers=_headers(token), content=body)
    assert answer.status_code == 422
    assert answer.text.startswith("refused: invalid: ")
    assert len(answer.text.splitlines()) == 1
    assert _state(path) == before


def test_a_denied_service_stays_removable_and_nothing_is_reached(tmp_path, kubectl):
    client, token, path, seen = _setup(tmp_path, context_deny=("invented-ctx-west",))
    old = path.read_bytes()
    answer = _removed(client, token, "demo-denied")
    assert answer.status_code == 200
    assert (path.parent / answer.json()["saved"]).read_bytes() == old
    assert kubectl.calls == []
    assert seen == []


def test_removed_service_leaves_page_status_and_requests(tmp_path):
    client, token, _, _ = _setup(tmp_path)
    assert f'{ROW}demo-orders">demo-orders</td>' in client.get("/").text
    assert _removed(client, token, "demo-orders").status_code == 200
    assert f'{ROW}demo-orders">demo-orders</td>' not in client.get("/").text
    assert _names(client, token) == ["demo-denied", "demo-ledger"]
    for route in ("/spec/demo-orders", "/proxy/demo-orders/x"):
        answer = client.get(route, headers=_headers(token))
        assert (answer.status_code, answer.text) == (404, "unknown service: demo-orders")


def test_removing_the_only_service_leaves_no_rows(tmp_path):
    text = SERVICES_TOML.split("\n\n", 1)[0] + "\n"
    client, token, path, _ = _setup(tmp_path, text=text)
    assert _removed(client, token, "demo-orders").status_code == 200
    assert load_registry(path) == ()
    assert ROW not in client.get("/").text
    assert _names(client, token) == []


def test_live_forward_ends_once_and_others_untouched(tmp_path):
    ended = []
    extra = {"live": lambda: ALL_RUNNING, "end_forward": ended.append}
    client, token, path, _ = _setup(tmp_path, extra=extra)
    held = next(s for s in load_registry(path) if s.name == "demo-orders")
    assert _removed(client, token, "demo-orders").status_code == 200
    assert ended == [held]


@pytest.mark.parametrize(
    "states", [{}, {"demo-orders": LiveState("stopped", "r")}], ids=["not-started", "stopped"]
)
def test_not_running_forward_ends_nothing(tmp_path, states):
    ended = []
    extra = {"live": lambda: states, "end_forward": ended.append}
    client, token, _, _ = _setup(tmp_path, extra=extra)
    assert _removed(client, token, "demo-orders").status_code == 200
    assert ended == []


def test_url_service_removed_without_kubectl(tmp_path, kubectl):
    ended = []
    extra = {"live": lambda: ALL_RUNNING, "end_forward": ended.append}
    client, token, _, seen = _setup(tmp_path, extra=extra)
    assert _removed(client, token, "demo-ledger").status_code == 200
    assert ended == []
    assert kubectl.calls == []
    assert seen == []


@pytest.mark.parametrize(
    "changes",
    [{"page_add_service": False}, {"given_file": False}],
    ids=["setting-off", "no-file"],
)
def test_setting_off_and_no_file_answer_as_unknown_route(tmp_path, changes):
    client, token, path, _ = _setup(tmp_path, **changes)
    before = _state(path)
    body = {"name": "demo-orders", "proof": _file_proof(path)}
    fallback = _post(client, "/invented/nowhere", token, body)
    assert (fallback.status_code, fallback.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    for route in PATHS:
        answer = _post(client, route, token, body)
        assert (answer.status_code, answer.text) == (fallback.status_code, fallback.text)
    assert _state(path) == before


def test_up_serves_the_routes_and_serve_never_does(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    for command in ("up", "serve"):
        with pytest.raises(SystemExit) as caught:
            cli.main([command])
        assert caught.value.code == 0
    up, serve = recorded
    up_paths = [route.path for route in up.routes]
    serve_paths = [route.path for route in serve.routes]
    for route in PATHS:
        assert route in up_paths
        assert route not in serve_paths


def test_get_is_refused_by_method(tmp_path):
    client, token, _, _ = _setup(tmp_path)
    answer = client.get(REMOVE_PREVIEW_PATH, headers=_headers(token))
    assert answer.status_code == 405
    assert answer.text == METHOD_REFUSAL


UP_TOKEN = "invented-remove-token-" + "0" * 21
UP_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'environment = "dev"\n'
    "readOnly = true\n"
    "\n"
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "http://ledger.example.test:8081/base"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


def test_up_removal_ends_live_forward_once(tmp_path, monkeypatch, kubectl):
    """Fails if `up` does not end a removed service's live forward exactly once, keeps reporting
    the service, or starts kubectl again."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: UP_TOKEN)
    path = tmp_path / "services.toml"
    path.write_text(UP_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    finished = []

    def process():
        return next(p for p in kubectl.processes if p.args[-2] == "svc/demo-orders")

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        client = _client(app)
        assert _removed(client, UP_TOKEN, "demo-orders").status_code == 200
        assert process().signals == ["terminate"]
        assert len(kubectl.calls) == 1
        assert _names(client, UP_TOKEN) == ["demo-ledger"]
        finished.append(True)

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    assert finished == [True]
    assert process().signals == ["terminate"]


def test_design_names_both_routes():
    text = (Path(__file__).parents[1] / "docs" / "DESIGN.md").read_text()
    flat = " ".join(text.split())
    assert "`POST /services/remove/preview`" in flat
    assert "`POST /services/remove/apply`" in flat
