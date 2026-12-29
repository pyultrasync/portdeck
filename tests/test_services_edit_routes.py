"""POST /services/edit/preview and /services/edit/apply: one named entry's previewed change and
its guarded rewrite from the page.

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
from portdeck.proxy import (
    EDIT_APPLY_PATH,
    EDIT_PREVIEW_PATH,
    METHOD_REFUSAL,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

SERVICES_TOML = (
    "# invented services for the edit route tests\n"
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 47311\n"
    "localPort = 47312\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev" # the dev cluster\n'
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
)
PATHS = [EDIT_PREVIEW_PATH, EDIT_APPLY_PATH]
CHANGE = {"name": "demo-orders", "values": {"environment": "staging"}}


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


def _setup(tmp_path: Path, given_file: bool = True, **changes):
    folder = tmp_path / "cfg"
    folder.mkdir()
    path = folder / "services.toml"
    path.write_text(SERVICES_TOML)
    seen, transport = _recorder()
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path, **changes),
        transport=transport,
        services_file=path if given_file else None,
    )
    client = _client(app)
    return client, _token(client), path, seen


def _headers(token: str) -> dict[str, str]:
    return {"x-portdeck-token": token, "x-portdeck-request": "1"}


def _post(client: TestClient, route: str, token: str, body: dict):
    return client.post(route, headers=_headers(token), json=body)


def _state(path: Path):
    return path.read_bytes(), sorted(os.listdir(path.parent))


def _previewed(client: TestClient, token: str, body: dict) -> dict:
    answer = _post(client, EDIT_PREVIEW_PATH, token, body)
    assert answer.status_code == 200
    return answer.json()


def test_preview_answers_the_entry_and_its_proof(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    before = _state(path)
    answer = _post(client, EDIT_PREVIEW_PATH, token, CHANGE)
    shown = services_rewrite.preview(
        path.read_bytes(), path, services_rewrite.Change("demo-orders", {"environment": "staging"})
    )
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-type"] == "application/json"
    assert answer.json() == {"entry": shown.text, "proof": shown.proof}
    assert _state(path) == before


def test_apply_with_the_proof_rewrites_and_saves_a_copy(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    old = path.read_bytes()
    proof = _previewed(client, token, CHANGE)["proof"]
    data = services_rewrite.preview(
        old, path, services_rewrite.Change("demo-orders", {"environment": "staging"})
    ).data
    answer = _post(client, EDIT_APPLY_PATH, token, {**CHANGE, "proof": proof})
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.json() == {"name": "demo-orders", "saved": "services.toml.1.bak"}
    assert path.read_bytes() == data
    assert (path.parent / "services.toml.1.bak").read_bytes() == old


CHECKS = ["remote-client", "host", "typed-visit", "cross-site", "no-request-header", "no-token",
          "wrong-token"]


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("case", CHECKS)
def test_request_checks_refuse_both_routes(tmp_path, case, route):
    client, token, path, _ = _setup(tmp_path)
    proof = _previewed(client, token, CHANGE)["proof"]
    before = _state(path)
    headers = _headers(token)
    if case == "remote-client":
        client = _client(client.app, host="192.0.2.10")
    elif case == "host":
        headers["host"] = "evil.example:9123"
    elif case == "typed-visit":
        headers["sec-fetch-site"] = "none"
    elif case == "cross-site":
        headers["sec-fetch-site"] = "cross-site"
    elif case == "no-request-header":
        del headers["x-portdeck-request"]
    elif case == "no-token":
        del headers["x-portdeck-token"]
    elif case == "wrong-token":
        headers["x-portdeck-token"] = "invented-wrong-token"
    answer = client.post(route, headers=headers, json={**CHANGE, "proof": proof})
    assert answer.status_code != 200
    assert ("staging" in answer.text) is False
    assert _state(path) == before


def _file_proof(path: Path) -> str:
    """A proof whose file part matches the file now, so apply reaches the core's own check."""
    return hashlib.sha256(path.read_bytes()).hexdigest() + ":0"


def _unknown(client, token, path):
    return {"name": "invented-missing", "values": {"environment": "dev"}, "proof": _file_proof(path)}


def _invalid_port(client, token, path):
    return {"name": "demo-orders", "values": {"localPort": "abc"}, "proof": _file_proof(path)}


def _changed_file(client, token, path):
    proof = _previewed(client, token, CHANGE)["proof"]
    with path.open("a") as file:
        file.write("# changed\n")
    return {**CHANGE, "proof": proof}


def _wrong_proof(client, token, path):
    other = {"name": "demo-orders", "values": {"environment": "test"}}
    return {**CHANGE, "proof": _previewed(client, token, other)["proof"]}


def _unconfirmed(client, token, path):
    body = {"name": "demo-orders", "values": {"readOnly": False}}
    data = path.read_bytes()
    proof = services_rewrite.preview(
        data, path, services_rewrite.Change("demo-orders", {"readOnly": False}), confirmed=True
    ).proof
    return {**body, "proof": proof}


CORE_REFUSALS = {
    "unknown": (_unknown, 404, True),
    "invalid": (_invalid_port, 422, True),
    "changed": (_changed_file, 409, False),
    "proof": (_wrong_proof, 409, False),
    "unconfirmed": (_unconfirmed, 422, True),
}


@pytest.mark.parametrize("reason", sorted(CORE_REFUSALS))
def test_core_refusals_write_nothing_and_name_one_reason(tmp_path, reason):
    client, token, path, _ = _setup(tmp_path)
    make, status, at_preview = CORE_REFUSALS[reason]
    body = make(client, token, path)
    before = _state(path)
    routes = PATHS if at_preview else [EDIT_APPLY_PATH]
    for route in routes:
        answer = _post(client, route, token, body)
        assert answer.status_code == status
        assert answer.text.startswith(f"refused: {reason}: ")
        assert len(answer.text.splitlines()) == 1
        assert _state(path) == before


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'["demo-orders"]',
        b'{"name": "demo-orders", "values": ["environment"]}',
        b'{"name": "demo-orders", "values": {"environment": null}}',
        b'{"name": 7, "values": {"environment": "dev"}}',
        b'{"values": {"environment": "dev"}}',
    ],
    ids=["non-json", "list", "values-list", "value-null", "name-number", "no-name"],
)
def test_a_malformed_body_is_refused_as_invalid(tmp_path, route, body):
    client, token, path, _ = _setup(tmp_path)
    before = _state(path)
    answer = client.post(route, headers=_headers(token), content=body)
    assert answer.status_code == 422
    assert answer.text.startswith("refused: invalid: ")
    assert len(answer.text.splitlines()) == 1
    assert _state(path) == before


def test_read_only_false_with_confirm_write_applies(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    body = {"name": "demo-orders", "values": {"readOnly": False}, "confirmWrite": True}
    proof = _previewed(client, token, body)["proof"]
    answer = _post(client, EDIT_APPLY_PATH, token, {**body, "proof": proof})
    assert answer.status_code == 200
    assert answer.json()["name"] == "demo-orders"
    assert "readOnly = false" in path.read_text()


def test_a_denied_service_stays_changeable_and_nothing_is_reached(tmp_path, kubectl):
    client, token, path, seen = _setup(tmp_path, context_deny=("invented-ctx-west",))
    old = path.read_bytes()
    body = {"name": "demo-denied", "values": {"localPort": 47399}}
    proof = _previewed(client, token, body)["proof"]
    answer = _post(client, EDIT_APPLY_PATH, token, {**body, "proof": proof})
    assert answer.status_code == 200
    assert "localPort = 47399" in path.read_text()
    assert (path.parent / answer.json()["saved"]).read_bytes() == old
    assert kubectl.calls == []
    assert seen == []


def _unknown_answers(client: TestClient, token: str) -> None:
    fallback = _post(client, "/invented/nowhere", token, CHANGE)
    assert (fallback.status_code, fallback.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    for route in PATHS:
        answer = _post(client, route, token, CHANGE)
        assert (answer.status_code, answer.text) == (fallback.status_code, fallback.text)


def test_setting_off_answers_as_unknown_route(tmp_path):
    client, token, path, _ = _setup(tmp_path, page_add_service=False)
    before = _state(path)
    _unknown_answers(client, token)
    assert _state(path) == before


def test_without_a_services_file_answers_as_unknown_route(tmp_path):
    client, token, path, _ = _setup(tmp_path, given_file=False)
    before = _state(path)
    _unknown_answers(client, token)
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
    assert EDIT_PREVIEW_PATH in up_paths
    assert EDIT_APPLY_PATH in up_paths
    assert EDIT_PREVIEW_PATH not in serve_paths
    assert EDIT_APPLY_PATH not in serve_paths


def test_get_is_refused_by_method(tmp_path):
    client, token, _, _ = _setup(tmp_path)
    answer = client.get(EDIT_PREVIEW_PATH, headers=_headers(token))
    assert answer.status_code == 405
    assert answer.text == METHOD_REFUSAL


def test_a_rename_previews_then_applies_under_the_new_name_only(tmp_path):
    client, token, path, _ = _setup(tmp_path)
    old = path.read_bytes()
    before = _state(path)
    body = {"name": "demo-orders", "values": {"name": "demo-renamed"}}
    shown = _previewed(client, token, body)
    assert 'name = "demo-renamed"' in shown["entry"]
    assert _state(path) == before
    answer = _post(client, EDIT_APPLY_PATH, token, {**body, "proof": shown["proof"]})
    assert answer.status_code == 200
    assert answer.json() == {"name": "demo-renamed", "saved": "services.toml.1.bak"}
    assert [s.name for s in load_registry(path)] == ["demo-renamed", "demo-denied"]
    assert (path.parent / "services.toml.1.bak").read_bytes() == old


@pytest.mark.parametrize("route", PATHS)
def test_a_new_name_already_taken_is_refused_and_writes_nothing(tmp_path, route):
    client, token, path, _ = _setup(tmp_path)
    before = _state(path)
    body = {"name": "demo-orders", "values": {"name": "demo-denied"}, "proof": _file_proof(path)}
    answer = _post(client, route, token, body)
    assert answer.status_code == 422
    assert answer.text == "refused: invalid: service demo-denied: name is used more than once"
    assert _state(path) == before
