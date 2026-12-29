"""The page's document load: it shows the spec route's reason and retries within a bound."""

import json
from pathlib import Path

import httpx
import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import LIVE_STATES
from portdeck.proxy import (
    CATALOG_RUNNING,
    FORWARD_PHRASES,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    LOAD_GAVE_UP,
    LOAD_UNREACHABLE,
    SPEC_FINAL_STATUS,
    STATUS_NOT_STARTED,
    _gate,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
DENYING = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    context_deny=("demo-*",),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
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
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "invented-ns"\n'
    'target = "deploy/orders-backend"\n'
    "remotePort = 8091\n"
    "localPort = 18091\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "sandbox-a"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "invented-ns"\n'
    'target = "deploy/billing-backend"\n'
    "remotePort = 8092\n"
    "localPort = 18092\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "sandbox-b"\n'
    "readOnly = true\n"
)
FIXED_TOKEN = "invented-page-token-" + "0" * 23
SPEC_CALL = 'customFetch("/spec/" + encodeURIComponent(c.slug))'


def _setup(handler=None, settings: Settings = SETTINGS, page_forward=None):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if handler is not None:
            return handler(request)
        return httpx.Response(200, content=b"ok")

    app = build_app(
        SERVICES, settings, transport=httpx.MockTransport(record), page_forward=page_forward
    )
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _script(page: str) -> str:
    return page.rsplit("<script>\n", 1)[1].split("</script>", 1)[0]


def _page() -> str:
    client, _ = _setup()
    return client.get("/").text


def test_the_page_shows_the_spec_routes_reason():
    """Fails if the page drops the spec route's first line as the row's reason or prints it
    as its own line."""
    page = _page()
    script = _script(page)
    assert "showReason(c, reason)" in script
    assert '(await response.text()).split("\\n")[0]' in script
    assert "reasons.set(c.slug, reason);" in script
    assert 'c.title + ": "' not in script
    assert "innerHTML" not in script
    assert "portdeck-load" not in page


def test_the_retry_requests_only_the_same_origin_spec_path():
    """Fails if the page fetches anything but the relative spec path, or reloads itself."""
    script = _script(_page())
    assert SPEC_CALL in script
    assert script.count("fetch(") == script.count("window.fetch(request)") == 1
    assert script.count("customFetch(") == 2
    assert script.count(SPEC_CALL) == 1
    assert "function customFetch(" in script
    for forbidden in ("http:", "https:", "://", "location.reload"):
        assert forbidden not in script


def test_the_retry_is_bounded_by_named_constants():
    """Fails if the retry bound or interval is not the named constants, or the bound is loose."""
    page = _page()
    script = _script(page)
    assert "const LOAD_ATTEMPTS = " + str(LOAD_ATTEMPTS) + ";" in page
    assert "const LOAD_EVERY_MS = " + str(LOAD_EVERY_MS) + ";" in page
    assert json.dumps(LOAD_UNREACHABLE) in page
    assert json.dumps(LOAD_GAVE_UP) in page
    assert 0 < LOAD_ATTEMPTS * LOAD_EVERY_MS <= 60_000
    for fragment in (
        "attempt <= LOAD_ATTEMPTS",
        "if (response.ok)",
        "response.status !== 502",
    ):
        assert fragment in script
    assert "clearReason" not in script


def test_only_loaded_documents_reach_scalar():
    """Fails if Scalar is mounted more than once or with documents that did not load."""
    page = _page()
    script = _script(page)
    assert "Promise.all(" not in script
    assert "  configs.forEach(async (c) => {\n" in script
    assert "content: documents[i]" in script
    assert page.count("Scalar.createApiReference(") == 1


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "connect-error",
            (
                "spec unavailable for demo-orders: nothing answering on 127.0.0.1:18080; "
                "is portdeck forward running?"
            ),
        ),
        ("server-error", "spec unavailable for demo-orders: upstream answered 500"),
        ("not-json", "spec unavailable for demo-orders: the response is not a JSON document"),
        (
            "no-version",
            "spec unavailable for demo-orders: the document declares no openapi or swagger version",
        ),
    ],
)
def test_every_spec_failure_body_is_one_named_line(handler, expected):
    """Fails if a spec failure is not its status with exactly its one named line as the body."""

    def answer(request: httpx.Request) -> httpx.Response:
        if handler == "connect-error":
            raise httpx.ConnectError("refused", request=request)
        if handler == "server-error":
            return httpx.Response(500, content=b"boom")
        if handler == "not-json":
            return httpx.Response(200, content=b"not json")
        return httpx.Response(200, content=b'{"paths": {}}')

    client, calls = _setup(answer)
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    assert response.status_code == (
        502 if handler in ("connect-error", "server-error") else SPEC_FINAL_STATUS
    )
    assert response.text == expected
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("path", "headers", "peer", "expected"),
    [
        ("/spec/demo-orders", "missing", "127.0.0.1", 403),
        ("/spec/demo-orders", "wrong", "127.0.0.1", 403),
        ("/spec/demo-orders", "valid", "192.0.2.10", 403),
        ("/spec/demo-orders", "foreign-host", "127.0.0.1", 403),
        ("/spec/demo-orders", "cross-site", "127.0.0.1", 403),
        ("/spec/no-such", "valid", "127.0.0.1", 404),
        ("/spec/demo-orders", "denied", "127.0.0.1", 403),
        ("/spec/demo-orders", "post", "127.0.0.1", 405),
        ("/status", "missing", "127.0.0.1", 403),
        ("/status", "wrong", "127.0.0.1", 403),
        ("/status", "valid", "192.0.2.10", 403),
        ("/status", "foreign-host", "127.0.0.1", 403),
        ("/status", "cross-site", "127.0.0.1", 403),
        ("/status", "post", "127.0.0.1", 405),
    ],
)
def test_spec_and_status_refuse_the_same_inputs_as_before(path, headers, peer, expected):
    """Fails if the spec or status route changes what it refuses, or a refusal reaches upstream."""
    client, calls = _setup(settings=DENYING if headers == "denied" else SETTINGS)
    token = _token(client)
    valid = {"x-portdeck-token": token}
    sent = {
        "missing": {},
        "wrong": {"x-portdeck-token": "wrong"},
        "valid": valid,
        "foreign-host": valid | {"host": "evil.example:9123"},
        "cross-site": valid | {"sec-fetch-site": "cross-site"},
        "denied": valid,
        "post": valid | {"x-portdeck-request": "1"},
    }[headers]
    method = "POST" if headers == "post" else "GET"
    caller = TestClient(client.app, base_url="http://127.0.0.1:9123", client=(peer, 50000))
    assert caller.request(method, path, headers=sent).status_code == expected
    assert calls == []


def test_page_forward_off_or_without_callables_serves_a_byte_identical_page(monkeypatch):
    """Fails if the page differs unless the setting is on and the callables are given."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    plain, _ = _setup(
        settings=Settings(
            port=9123,
            registry_path=Path("/nonexistent"),
            page_forward=False,
            page_add_service=False,
            page_discovery=False,
        )
    )
    off_given, _ = _setup(
        settings=Settings(
            port=9123,
            registry_path=Path("/nonexistent"),
            page_forward=False,
            page_add_service=False,
            page_discovery=False,
        ),
        page_forward=(lambda s: None, lambda s: None),
    )
    on_none, _ = _setup(
        settings=Settings(
            port=9123,
            registry_path=Path("/nonexistent"),
            page_forward=True,
            page_add_service=False,
            page_discovery=False,
        ),
        page_forward=None,
    )
    assert plain.get("/").content == off_given.get("/").content == on_none.get("/").content


def test_up_serves_the_serve_page_with_the_gate(tmp_path, monkeypatch, kubectl):
    """Fails if `portdeck up` serves other than the `portdeck serve` page with the gate."""
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    pages = []

    def serve_runner(app, host, port):
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        pages.append(client.get("/").content)

    monkeypatch.setattr(cli, "_run_server", serve_runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0

    kubectl.respond_live("deploy/orders-backend", ["Forwarding from 127.0.0.1:18091 -> 8091"])
    kubectl.respond_live("deploy/billing-backend", ["Forwarding from 127.0.0.1:18092 -> 8092"])

    def up_runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        pages.append(client.get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", up_runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    assert len(pages) == 2
    assert pages[1] == with_contexts(_gate(pages[0].decode())).encode()
    assert pages[0] != pages[1]
    assert b"loadDocument" in pages[0]


SHOW_REFERENCE = (
    "function showReference(documents) {\n"
    "  const loaded = configs.flatMap(({ url, basePath, ...c }, i) =>\n"
    "    documents[i] === null ? [] : [{ ...c, servers: [{ url: c.servers[0].url + basePath }],\n"
    "      content: documents[i], customFetch }]);\n"
    '  const first = loaded.findIndex((c) => c.slug === heldAddress.get("view"));\n'
    "  if (first > 0) {\n"
    "    loaded.unshift(...loaded.splice(first, 1));\n"
    "  }\n"
    '  viewerEmpty.toggleAttribute("hidden", loaded.length > 0);\n'
    "  if (loaded.length === 0) {\n"
    "    return;\n"
    "  }\n"
    "  if (reference === null) {\n"
    '    reference = Scalar.createApiReference("#app", loaded);\n'
    "  } else {\n"
    "    reference.updateConfiguration(loaded);\n"
    "  }\n"
    "}\n"
)
RETRY_DOCUMENT = (
    "async function retryDocument(c) {\n"
    "  outcomes.delete(c.slug);\n"
    "  outcomes.set(c.slug, await loadDocument(c));\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
)
TRIGGER = (
    "          const turned = entry.state === CATALOG_RUNNING\n"
    "            && forwardStates.get(c.slug) !== CATALOG_RUNNING;\n"
    "          forwardStates.set(c.slug, entry.state);\n"
    "          if (turned && outcomes.get(c.slug) === null) {\n"
    "            retryDocument(c);\n"
    "          }\n"
)


def _catalog_script(page: str) -> str:
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def test_a_change_to_running_after_a_give_up_loads_the_document_again():
    """Fails if a change to running does not retry a document that gave up."""
    page = _page()
    catalog = _catalog_script(page)
    assert 'const CATALOG_RUNNING = "running";' in catalog
    assert "const forwardStates = new Map();" in catalog
    assert TRIGGER in catalog
    reason = "reasonSpan.replaceChildren(wordsSpan(entry.reason));\n"
    assert reason + TRIGGER in catalog
    assert CATALOG_RUNNING in LIVE_STATES
    assert RETRY_DOCUMENT in _script(page)


def test_no_retry_for_another_state_or_a_loaded_or_loading_document():
    """Fails if the retry can fire for another state or a loaded or loading document."""
    page = _page()
    catalog = _catalog_script(page)
    assert catalog.count("retryDocument(") == 2  # the running trigger and loadAgain
    assert "if (turned && outcomes.get(c.slug) === null) {\n            retryDocument(c);\n" in (
        catalog
    )
    # The phrase table is display data that names every state; the rest names no other state.
    table = "const FORWARD_PHRASES = " + json.dumps(FORWARD_PHRASES) + ";\n"
    assert catalog.count(table) == 1
    for state in [s for s in LIVE_STATES if s != CATALOG_RUNNING] + [STATUS_NOT_STARTED]:
        assert json.dumps(state) not in catalog.replace(table, "")
    assert RETRY_DOCUMENT.startswith(
        "async function retryDocument(c) {\n  outcomes.delete(c.slug);\n"
    )
    assert page.count("retryDocument(") == 3


def test_the_retry_reuses_the_bounded_load():
    """Fails if the retry runs its own loop or timing instead of the bounded load."""
    page = _page()
    assert "await loadDocument(c)" in RETRY_DOCUMENT
    assert page.count("for (let attempt") == 1
    assert page.count("attempt <= LOAD_ATTEMPTS") == 1
    assert page.count("setTimeout(") == 2
    assert page.count("LOAD_GAVE_UP") == 2


def test_the_retried_document_reaches_scalar_through_one_mount():
    """Fails if a retried document mounts Scalar a second time."""
    page = _page()
    main = _script(page)
    assert SHOW_REFERENCE in main
    assert page.count("Scalar.createApiReference(") == 1
    assert page.count("updateConfiguration(") == 1
    assert "Scalar.createApiReference(" in SHOW_REFERENCE
    assert "updateConfiguration(" in SHOW_REFERENCE
    assert page.count("showReference(") == 5  # the two loads, and the view press twice
    assert "    showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n" in main


def test_the_page_still_never_reloads_itself():
    """Fails if the page, with or without the forward control, can reload itself."""
    client, _ = _setup(
        settings=Settings(
            port=9123,
            registry_path=Path("/nonexistent"),
            page_forward=True,
            page_add_service=False,
            page_discovery=False,
        ),
        page_forward=(lambda s: None, lambda s: None),
    )
    for page in (_page(), client.get("/").text):
        for forbidden in (
            "location.reload",
            "location.assign",
            "location.replace",
            "location.href",
            "window.location =",
            "document.location",
            "http-equiv",
        ):
            assert forbidden not in page


PER_SERVICE_SET = "outcomes.set(c.slug, await loadDocument(c));"
PER_SERVICE_SHOW = "showReference(configs.map((d) => outcomes.get(d.slug) ?? null));"


def test_no_document_load_waits_for_every_other_load():
    """Fails if the page joins the document loads before the reference is first shown."""
    page = _page()
    main = _script(page)
    for join in (
        "Promise.all(",
        "Promise.allSettled(",
        "Promise.any(",
        "Promise.race(",
        "map(loadDocument)",
        "(documents) =>",
    ):
        assert join not in page
    # only the retry wait's `new Promise` inside loadDocument
    assert page.count("Promise") == 1
    assert "  configs.forEach(async (c) => {\n" in main
    # definition, retryDocument, per-service load
    assert main.count("loadDocument(") == 3


def test_each_outcome_is_recorded_at_the_end_of_its_own_load():
    """Fails if a load outcome is recorded anywhere but at the end of that service's own load."""
    page = _page()
    lines = [line.strip() for line in page.split("\n")]
    marks = [i for i, line in enumerate(lines) if "outcomes.set(" in line]
    assert len(marks) == 2
    for i in marks:
        assert lines[i] == PER_SERVICE_SET
        assert lines[i + 1] == PER_SERVICE_SHOW
    assert PER_SERVICE_SET in RETRY_DOCUMENT


def test_a_forward_turning_running_reaches_its_load_without_waiting_for_others():
    """Fails if the running trigger changed or depends on every load ending."""
    page = _page()
    catalog = _catalog_script(page)
    assert TRIGGER in catalog
    assert RETRY_DOCUMENT in _script(page)
    assert page.count("retryDocument(") == 3
    assert page.count('customFetch("/spec/"') == 1
    assert "documents[i])" not in page.split("function showReference", 1)[0]
