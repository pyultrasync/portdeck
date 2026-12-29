"""The one-press add route: selected listed services probed and appended in one write.

In-process only, invented names only. listed_forward is faked through build_app's own parameter,
and the probe answers through an httpx.MockTransport; no kubectl, cluster or network is reached.
"""

import hashlib
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, writer
from portdeck.forward import ListedForward
from portdeck.proxy import (
    DISCOVERY_BAD_NAMESPACE,
    DISCOVERY_DENIED,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
    LISTED_BAD_SERVICE,
    ONE_PRESS_ADD_SETTING,
    ONE_PRESS_INVALID,
    ONE_PRESS_PATH,
    ONE_PRESS_PROBING_OFF,
    ONE_PRESS_TWICE,
    PROBE_ALL_LIMIT,
    PROBE_PHRASES,
    SERVICES_READ_HEADER,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
EAST = "invented-ctx-east"
NORTH = "invented-ctx-north"
WEST = "invented-ctx-west"
NAMESPACE = "demo"
REGISTERED = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{EAST}"\n'
    f'namespace = "{NAMESPACE}"\n'
    'target = "service/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
SECOND = (
    "\n[[services]]\n"
    'name = "demo-orders-demo"\n'
    f'context = "{EAST}"\n'
    f'namespace = "{NAMESPACE}"\n'
    'target = "service/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18090\n"
    'environment = "dev"\n'
    "readOnly = true\n"
)
SPEC = {"openapi": "3.1.0", "info": {"title": "invented", "version": "1"}, "paths": {}}
# local port -> how the forwarded service answers
FOUND_PORT, NO_DOC_PORT, WEB_PORT, REFUSED_PORT = 41001, 41002, 41003, 41004
KINDS = {
    "sample-found": FOUND_PORT,
    "demo-orders": FOUND_PORT,
    "sample-blank": NO_DOC_PORT,
    "sample-web": WEB_PORT,
    "sample-refused": REFUSED_PORT,
}
FORWARD_FAILED_REASON = "invented forward failure reason"


def _answer(request: httpx.Request) -> httpx.Response:
    port = request.url.port
    if port == FOUND_PORT:
        if request.url.path == "/openapi.json":
            return httpx.Response(
                200, headers={"content-type": "application/json"},
                content=json.dumps(SPEC).encode(),
            )
        return httpx.Response(404)
    if port == WEB_PORT:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html></html>")
    if port == REFUSED_PORT:
        raise httpx.ConnectError("refused", request=request)
    return httpx.Response(404)


class Forwards:
    """The fake listed_forward: each service name opens its kind's port or fails with a reason."""

    def __init__(self):
        self.entered: list[tuple[str, str, str]] = []

    @contextmanager
    def __call__(self, context: str, namespace: str, name: str):
        self.entered.append((context, namespace, name))
        if name in KINDS:
            yield ListedForward(port=8080, local_port=KINDS[name])
        else:
            yield FORWARD_FAILED_REASON


def _settings(path: Path, **changes) -> Settings:
    return Settings(
        port=9123,
        registry_path=path,
        discovery_contexts=(EAST, NORTH, WEST),
        context_deny=(WEST,),
        **changes,
    )


def _setup(tmp_path: Path, text: str = REGISTERED, forwards=None, **changes):
    path = tmp_path / "services.toml"
    path.write_text(text)
    forwards = forwards if forwards is not None else Forwards()
    app = build_app(
        load_registry(path),
        _settings(path, **changes),
        transport=httpx.MockTransport(_answer),
        services_file=path,
        list_services=lambda context, namespace: ("demo-orders", "sample-found"),
        spec_probe=True,
        listed_forward=forwards,
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client, path, forwards


def _headers(client: TestClient) -> dict:
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return {"x-portdeck-token": token, "x-portdeck-request": "1"}


def _listing(client: TestClient, context: str = EAST) -> httpx.Response:
    return client.get(
        DISCOVERY_PATH, params={"context": context, "namespace": NAMESPACE},
        headers=_headers(client),
    )


def _pick(service: str, context: str = EAST, namespace: str = NAMESPACE) -> dict:
    return {"context": context, "namespace": namespace, "service": service}


def _press(client: TestClient, selected, read: object = "", environment="dev", **extra):
    body = {"selected": selected, "environment": environment, "read": read, **extra}
    body = {k: v for k, v in body.items() if v is not None}
    return client.post(ONE_PRESS_PATH, content=json.dumps(body), headers=_headers(client))


def _read(client: TestClient) -> str:
    return _listing(client).headers[SERVICES_READ_HEADER]


def test_found_no_document_and_web_page_are_added_in_one_write(tmp_path, monkeypatch):
    """Fails unless all three addable kinds are appended read-only in exactly one write."""
    client, path, _ = _setup(tmp_path)
    calls = []
    real = writer.add_all

    def counting(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    def never(*args, **kwargs):
        raise AssertionError("writer.add must not be called")

    monkeypatch.setattr(writer, "add_all", counting)
    monkeypatch.setattr(writer, "add", never)
    selected = [_pick("sample-found"), _pick("sample-blank"), _pick("sample-web")]
    answer = _press(client, selected, read=_read(client))
    assert answer.status_code == 200
    content = answer.json()
    assert len(calls) == 1
    assert [r["outcome"] for r in content["results"]] == ["found", "no-document", "no-document"]
    assert [r["name"] for r in content["results"]] == ["sample-found", "sample-blank", "sample-web"]
    assert content["written"] is True
    assert content["needs"] is None
    assert content["renames"] == []
    assert content["next_start"] == []
    loaded = {s.name: s for s in load_registry(path)}
    assert loaded["sample-found"].openapi_path == "/openapi.json"
    for name in ("sample-blank", "sample-web"):
        assert loaded[name].openapi_path is None
        assert loaded[name].openapi_file is None
    for name in ("sample-found", "sample-blank", "sample-web"):
        assert loaded[name].read_only is True
        assert loaded[name].target == f"service/{name}"
        assert loaded[name].remote_port == 8080
        assert loaded[name].environment == "dev"


def test_refused_and_forward_failed_are_not_added(tmp_path):
    """Fails if a refused probe or a failed forward reaches the file or loses its reason."""
    client, path, _ = _setup(tmp_path)
    selected = [_pick("sample-refused"), _pick("sample-gone"), _pick("sample-found")]
    content = _press(client, selected, read=_read(client)).json()
    refused, failed, found = content["results"]
    assert refused["outcome"] == "not-added"
    assert refused["reason"] == PROBE_PHRASES["refused"]
    assert refused["name"] is None
    assert failed["outcome"] == "not-added"
    assert failed["state"] == "forward-failed"
    assert failed["reason"] == PROBE_PHRASES["forward-failed"] + ": " + FORWARD_FAILED_REASON
    assert found["outcome"] == "found"
    names = [s.name for s in load_registry(path)]
    assert names == ["demo-orders", "sample-found"]


def test_a_registered_name_is_renamed(tmp_path):
    """Fails unless a registered name becomes name-namespace, and the rename is answered."""
    client, path, _ = _setup(tmp_path)
    content = _press(client, [_pick("demo-orders")], read=_read(client)).json()
    assert content["results"][0]["name"] == "demo-orders-demo"
    assert content["renames"] == [{"from": "demo-orders", "to": "demo-orders-demo"}]
    assert [s.name for s in load_registry(path)] == ["demo-orders", "demo-orders-demo"]


def test_both_short_forms_taken_renames_with_the_context(tmp_path):
    """Fails unless name and name-namespace both taken gives name-namespace-context."""
    client, path, _ = _setup(tmp_path, text=REGISTERED + SECOND)
    content = _press(client, [_pick("demo-orders")], read=_read(client)).json()
    chosen = f"demo-orders-demo-{EAST}"
    assert content["results"][0]["name"] == chosen
    assert content["renames"] == [{"from": "demo-orders", "to": chosen}]
    assert chosen in [s.name for s in load_registry(path)]


def test_every_form_taken_is_not_added(tmp_path):
    """Fails unless a service whose every name form is taken is answered not-added."""
    third = SECOND.replace('"demo-orders-demo"', f'"demo-orders-demo-{EAST}"').replace(
        "18090", "18091"
    )
    client, path, _ = _setup(tmp_path, text=REGISTERED + SECOND + third)
    before = path.read_bytes()
    content = _press(client, [_pick("demo-orders")], read=_read(client)).json()
    (result,) = content["results"]
    assert result["outcome"] == "not-added"
    assert result["reason"] == (
        f"demo-orders, demo-orders-demo and demo-orders-demo-{EAST} are all taken"
    )
    assert content["written"] is False
    assert path.read_bytes() == before


def test_a_name_shared_in_the_press_skips_the_bare_form(tmp_path):
    """Fails unless two selected services of one name both take a longer form, in order."""
    client, path, _ = _setup(tmp_path)
    selected = [_pick("demo-orders"), _pick("demo-orders", context=NORTH)]
    content = _press(client, selected, read=_read(client)).json()
    chosen = ["demo-orders-demo", f"demo-orders-demo-{NORTH}"]
    assert [r["name"] for r in content["results"]] == chosen
    assert content["renames"] == [{"from": "demo-orders", "to": to} for to in chosen]
    assert [s.name for s in load_registry(path)] == ["demo-orders", *chosen]


def test_a_file_changed_since_the_listing_is_refused_before_any_probe(tmp_path):
    """Fails unless a file appended to after the listing answers 409 and nothing is probed."""
    client, path, forwards = _setup(tmp_path)
    read = _read(client)
    with path.open("a") as file:
        file.write("\n# invented hand edit\n")
    before = path.read_bytes()
    answer = _press(client, [_pick("sample-found")], read=read)
    assert answer.status_code == 409
    assert answer.text.startswith("refused: changed:")
    assert path.read_bytes() == before
    assert forwards.entered == []


def test_probes_run_at_most_the_limit_at_once(tmp_path):
    """Fails unless exactly PROBE_ALL_LIMIT listed forwards are open at the peak."""
    lock = threading.Lock()
    barrier = threading.Barrier(PROBE_ALL_LIMIT, timeout=5)
    state = {"now": 0, "peak": 0}

    @contextmanager
    def counted(context, namespace, name):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        try:
            barrier.wait()
            yield "invented busy reason"
        finally:
            with lock:
                state["now"] -= 1

    client, _, _ = _setup(tmp_path, forwards=counted)
    selected = [_pick(f"sample-{i}") for i in range(2 * PROBE_ALL_LIMIT)]
    content = _press(client, selected, read=_read(client)).json()
    assert len(content["results"]) == 2 * PROBE_ALL_LIMIT
    assert state["peak"] == PROBE_ALL_LIMIT


def test_adding_off_probes_and_writes_nothing(tmp_path):
    """Fails unless adding off answers every result, writes nothing and names the setting."""
    client, path, _ = _setup(tmp_path, page_add_service=False)
    listing = _listing(client)
    assert listing.status_code == 200
    assert SERVICES_READ_HEADER not in listing.headers
    before = path.read_bytes()
    selected = [_pick("sample-found"), _pick("sample-blank")]
    answer = _press(client, selected, read=None, environment=None)
    assert answer.status_code == 200
    content = answer.json()
    assert [r["service"] for r in content["results"]] == ["sample-found", "sample-blank"]
    assert content["written"] is False
    assert content["needs"] == ONE_PRESS_ADD_SETTING == "PORTDECK_PAGE_ADD_SERVICE"
    assert path.read_bytes() == before


def test_probing_off_refuses_naming_the_setting(tmp_path):
    """Fails unless probing off answers 403 naming PORTDECK_PAGE_DISCOVERY and opens nothing."""
    client, _, forwards = _setup(tmp_path, page_discovery=False)
    answer = _press(client, [_pick("sample-found")], read="x")
    assert answer.status_code == 403
    assert answer.text == ONE_PRESS_PROBING_OFF
    assert "PORTDECK_PAGE_DISCOVERY" in answer.text
    assert forwards.entered == []


def test_the_listing_answers_the_file_digest(tmp_path):
    """Fails unless the listing's read header is the SHA-256 of the file's bytes."""
    client, path, _ = _setup(tmp_path)
    assert _read(client) == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("selected", "status", "line"),
    [
        ([_pick("sample-found", context="invented-ctx-south")], 403, DISCOVERY_NOT_ALLOWED),
        ([_pick("sample-found", context=WEST)], 403, DISCOVERY_DENIED),
        ([_pick("sample-found", namespace="Not_A_Name")], 422, DISCOVERY_BAD_NAMESPACE),
        ([_pick("Not_A_Name")], 422, LISTED_BAD_SERVICE),
        ([_pick("sample-found"), _pick("sample-found")], 422, ONE_PRESS_TWICE),
        ([], 422, ONE_PRESS_INVALID),
        ("sample-found", 422, ONE_PRESS_INVALID),
        ([{"context": EAST, "namespace": NAMESPACE}], 422, ONE_PRESS_INVALID),
        ([_pick("sample-found"), "sample-blank"], 422, ONE_PRESS_INVALID),
    ],
)
def test_refusals_come_before_any_forward(tmp_path, selected, status, line):
    """Fails unless each bad selection is refused with its line and no forward is opened."""
    client, path, forwards = _setup(tmp_path)
    before = path.read_bytes()
    answer = _press(client, selected, read=_read(client))
    assert answer.status_code == status
    assert answer.text == line
    assert forwards.entered == []
    assert path.read_bytes() == before


def test_a_body_that_is_not_json_is_invalid(tmp_path):
    """Fails unless a body that does not parse is refused as invalid."""
    client, _, forwards = _setup(tmp_path)
    answer = client.post(ONE_PRESS_PATH, content=b"{not json", headers=_headers(client))
    assert answer.status_code == 422
    assert answer.text == ONE_PRESS_INVALID
    assert forwards.entered == []


def test_a_missing_environment_is_refused(tmp_path):
    """Fails unless a press with adding on and no environment is refused before any forward."""
    client, _, forwards = _setup(tmp_path)
    answer = _press(client, [_pick("sample-found")], read=_read(client), environment=" ")
    assert answer.status_code == 422
    assert answer.text == "refused: invalid: missing required field: environment"
    assert forwards.entered == []


def test_a_missing_token_is_refused(tmp_path):
    """Fails unless a press without the token answers 403 and opens nothing."""
    client, _, forwards = _setup(tmp_path)
    body = {"selected": [_pick("sample-found")], "environment": "dev", "read": ""}
    answer = client.post(
        ONE_PRESS_PATH, content=json.dumps(body), headers={"x-portdeck-request": "1"}
    )
    assert answer.status_code == 403
    assert forwards.entered == []


def test_added_services_show_in_the_status_as_not_started(tmp_path):
    """Fails unless each service a press adds joins the app's status report at once."""
    client, _, _ = _setup(tmp_path)
    _press(client, [_pick("sample-found"), _pick("sample-web")], read=_read(client))
    report = client.get("/status", headers=_headers(client)).json()
    states = {row["name"]: row["state"] for row in report}
    assert states["sample-found"] == "not-started"
    assert states["sample-web"] == "not-started"


def test_up_serves_the_route_and_serve_never_does(tmp_path, monkeypatch):
    """Fails unless `up`, with only the listing's contexts set, serves the route and `serve`
    never does."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", EAST)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    for command in ("up", "serve"):
        with pytest.raises(SystemExit) as caught:
            cli.main([command])
        assert caught.value.code == 0
    up, serve = recorded
    assert ONE_PRESS_PATH in [route.path for route in up.routes]
    assert ONE_PRESS_PATH not in [route.path for route in serve.routes]


def test_the_design_describes_the_one_press_add():
    """Fails if docs/DESIGN.md does not describe the route and its confirmation exception."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "the press itself is the confirmation" in design
    assert "POST /discovery/add" in design
