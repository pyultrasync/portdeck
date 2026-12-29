"""The page's read-only service catalog, read from the rendered page and the status route.

No socket is opened and no browser runs: the app runs under TestClient and the page is checked
as text. kubectl is reached only through the one fake in tests/conftest.py.
"""

import html
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.page import _words
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    OPERATION_METHODS,
    READ_ONLY_MARK,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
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
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="invented-ns",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-west",
        namespace="invented-ns",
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
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "invented-ns"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)
# loadDocument as rendered from the page: the pre-catalog load without the retired
# clearReason call.
LOAD_DOCUMENT = (
    "async function loadDocument(c) {\n"
    "  if (c.noDocument === true) {\n"
    "    return null;\n"
    "  }\n"
    "  let reason = LOAD_UNREACHABLE;\n"
    "  for (let attempt = 1; attempt <= LOAD_ATTEMPTS; attempt++) {\n"
    "    reason = LOAD_UNREACHABLE;\n"
    "    try {\n"
    '      const response = await customFetch("/spec/" + encodeURIComponent(c.slug));\n'
    "      if (response.ok) {\n"
    '        c.basePath = response.headers.get("x-portdeck-base-path") ?? "";\n'
    "        return await response.text();\n"
    "      }\n"
    '      reason = (await response.text()).split("\\n")[0];\n'
    "      if (response.status !== 502) {\n"
    "        showReason(c, reason);\n"
    "        return null;\n"
    "      }\n"
    "    } catch (error) {}\n"
    "    showReason(c, reason);\n"
    "    if (c.address === true) {\n"
    "      return null;\n"
    "    }\n"
    "    if (attempt < LOAD_ATTEMPTS) {\n"
    "      await new Promise((resolve) => setTimeout(resolve, LOAD_EVERY_MS));\n"
    "    }\n"
    "  }\n"
    "  showReason(c, reason + LOAD_GAVE_UP);\n"
    "  return null;\n"
    "}\n"
)


def _client(settings: Settings = SETTINGS, services: tuple[Service, ...] = SERVICES):
    app = build_app(services, settings)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _page(services: tuple[Service, ...] = SERVICES) -> str:
    return _client(services=services).get("/").text


def _catalog(page: str) -> str:
    return page.split('<section id="portdeck-catalog">', 1)[1].split("</section>", 1)[0]


def _catalog_script(page: str) -> str:
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def _main_script(page: str) -> str:
    return page.rsplit("<script>\n", 1)[1].split("</script>", 1)[0]


def test_the_catalog_lists_each_service_with_its_environment():
    """Fails if the catalog does not show one row per service, in registry order."""
    rows = _catalog(_page()).split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    lines = [line for line in rows.split("\n") if line]
    assert len(lines) == len(SERVICES)
    for line, service in zip(lines, SERVICES, strict=True):
        assert line.startswith("<tr>")
        mark = f" {READ_ONLY_MARK}" if service.read_only else ""
        assert (
            f'<td data-col="service" title="{service.name}">{service.name}</td>'
            f'<td data-col="environment">{_words(service.environment + mark)}</td>'
        ) in line


def test_the_catalog_reads_status_once_through_customfetch():
    """Fails if the catalog reads /status other than once through the page's customFetch."""
    page = _page()
    script = _catalog_script(page)
    assert script.count("customFetch(") == 1
    assert 'customFetch("/status")' in script
    assert page.count("/status") == 1
    for text in ("window.fetch", "http:", "://"):
        assert text not in script
    main = _main_script(page)
    assert "function customFetch(input, init) {\n" in main
    assert (
        "  if (new URL(request.url).origin === window.location.origin) {\n"
        f"    request.headers.set({json.dumps(TOKEN_HEADER)}, token);\n"
    ) in main
    assert main.count(f"request.headers.set({json.dumps(TOKEN_HEADER)}") == 1


def test_the_catalog_refreshes_in_place():
    """Fails if the catalog does not poll on a timer and write state and reason as text."""
    script = _catalog_script(_page())
    assert "setTimeout(refreshCatalog, CATALOG_EVERY_MS)" in script
    assert f"const CATALOG_EVERY_MS = {CATALOG_EVERY_MS};" in script
    assert ".textContent = FORWARD_PHRASES[entry.state] ?? entry.state;" in script
    assert "reasonSpan.replaceChildren(wordsSpan(entry.reason));" in script
    for text in ("location", "reload", "innerHTML"):
        assert text not in script


def test_the_catalog_shows_the_existing_document_load_outcome():
    """Fails if the catalog reads documents again instead of using the page's own load."""
    page = _page()
    main = _main_script(page)
    script = _catalog_script(page)
    assert main.count("outcomes.set(c.slug, await loadDocument(c))") == 2
    assert "reasons.set(c.slug, reason)" in main
    assert "outcomes.get(c.slug)" in script
    assert "reasons.get(c.slug)" in script
    assert json.dumps(list(OPERATION_METHODS)) in script
    assert "/spec/" not in script
    assert page.count('customFetch("/spec/"') == 1


def test_load_document_is_unchanged():
    """Fails if the catalog changed the page's document load, its retry or its give-up."""
    main = _main_script(_page())
    start = main.index("async function loadDocument(c) {")
    end = main.index("\n}\n", start) + len("\n}\n")
    assert main[start:end] == LOAD_DOCUMENT


def test_the_catalog_adds_no_control_and_no_route():
    """Fails if the catalog adds a control other than load again, a forward call or a route."""
    client = _client()
    page = client.get("/").text
    text = _catalog(page) + _catalog_script(page)
    for fragment in ("<button", "<form", "/forward/", "POST", "onclick"):
        assert fragment not in text
    assert text.count("addEventListener(") == 1
    assert 'button.addEventListener("click", () => loadAgain(c));' in text
    assert not SETTINGS.page_forward
    assert [r.path for r in client.app.routes] == [
        "/",
        "/spec/{service}",
        "/status",
        "/calls/{service}",
        "/viewer/standalone.js",
        "/proxy/{service}/{path:path}",
    ]


def test_the_catalog_shows_no_context_target_or_port():
    """Fails if the catalog shows a context, target, port or the dashboard's address."""
    page = _page()
    text = _catalog(page) + _catalog_script(page)
    for service in SERVICES:
        for detail in (
            service.context,
            service.target,
            str(service.local_port),
            str(service.remote_port),
        ):
            assert detail not in text
    assert "9123" not in text
    assert "127.0.0.1" not in text


def test_serve_serves_the_catalog_and_every_service_is_not_started(tmp_path, monkeypatch, kubectl):
    """Fails if `portdeck serve` serves no catalog, reports a live state, or starts kubectl."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    apps = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: apps.append(app))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    client = TestClient(apps[0], base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    catalog = _catalog(client.get("/").text)
    assert (
        '<tr><td data-col="namespace" title="invented-ns">invented-ns</td>'
        '<td data-col="service" title="demo-orders">demo-orders</td>'
        '<td data-col="environment">'
        '<span title="dev"><span class="portdeck-word">dev</span></span></td>'
    ) in catalog
    assert (
        '<tr><td data-col="namespace" title="invented-ns">invented-ns</td>'
        '<td data-col="service" title="sample-billing">sample-billing</td>'
        f'<td data-col="environment">{_words(f"staging {READ_ONLY_MARK}")}</td>'
    ) in catalog
    response = client.get("/status", headers={TOKEN_HEADER: _token(client)})
    assert response.json() == [
        {"name": "demo-orders", "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED},
        {"name": "sample-billing", "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED},
    ]
    assert kubectl.calls == []


def test_catalog_cells_are_escaped():
    """Fails if a service name or environment reaches the catalog unescaped."""
    name = 'demo"<b>&'
    environment = "dev<i>"
    service = Service(
        name=name,
        context="invented-ctx-east",
        namespace="invented-ns",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment=environment,
        read_only=False,
    )
    catalog = _catalog(_page((service,)))
    assert (
        f'<td data-col="service" title="{html.escape(name)}">{html.escape(name)}</td>'
        '<td data-col="environment">'
        '<span title="dev&lt;i&gt;"><span class="portdeck-word">dev&lt;i&gt;</span></span></td>'
    ) in catalog
    assert name not in catalog
    assert environment not in catalog
    assert "<b>" not in catalog
    assert "<i>" not in catalog


def test_with_no_services_the_catalog_has_no_rows():
    """Fails if an empty registry renders catalog rows or starts the catalog poll."""
    page = _page(())
    assert "<tr><td" not in _catalog(page)
    assert "if (configs.length > 0) {\n  refreshCatalog();\n}\n" in _catalog_script(page)
