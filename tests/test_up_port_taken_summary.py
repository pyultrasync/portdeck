"""The port-taken summary line above the services table.

Pages are read as text, no browser is used, and kubectl is reached through no path.
"""

import ast
import inspect
import json
import secrets
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck.forward import REASON_PORT_TAKEN
from portdeck.proxy import (
    CATALOG_HEADING,
    FILTER_ELEMENT,
    PORT_TAKEN_ELEMENT,
    PORT_TAKEN_HINT,
    PORT_TAKEN_LINE,
    PORT_TAKEN_MIN,
    PORT_TAKEN_REASON,
    SERVICES_HEAD_OPEN,
    TOOLBAR_CLOSE,
    TOOLBAR_OPEN,
    _gate,
    _page,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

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
    Service(
        name="sample-billing",
        context="invented-ctx-west",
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
    'namespace = "demo"\n'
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
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)
ENTRY = {
    "name": "invented-new",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-new",
    "remotePort": 8080,
    "localPort": 18090,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
NOWHERE = Path("/nonexistent")
SETTINGS = Settings(port=9123, registry_path=NOWHERE)
FIXED_TOKEN = "invented-page-token-" + "0" * 23
NAMING = "PORTDECK_UP_END_LEFTOVERS"
CATALOG_OPEN = '<script id="portdeck-catalog-script">\n'


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _get(app) -> str:
    return _client(app).get("/").text


def _token(page: str) -> str:
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def test_the_summary_element_sits_above_the_services_table():
    """Fails if the summary is not beside the heading above the banner and toolbar, or repeats."""
    page = _get(build_app(SERVICES, SETTINGS))
    assert (
        '<section id="portdeck-catalog">\n'
        + SERVICES_HEAD_OPEN
        + CATALOG_HEADING
        + '<span id="portdeck-summary">services: '
        + str(len(SERVICES))
        + "</span>\n"
        + "</div>\n"
        + PORT_TAKEN_ELEMENT
        + TOOLBAR_OPEN
        + FILTER_ELEMENT
        + TOOLBAR_CLOSE
        + '<table aria-describedby="portdeck-summary">\n'
    ) in page
    assert page.count('id="portdeck-port-taken"') == 1


def test_the_script_counts_port_taken_rows_from_the_status_read():
    """Fails if the line is not counted from the existing status read by exact reason match."""
    page = _get(build_app(SERVICES, SETTINGS))
    script = page.split(CATALOG_OPEN, 1)[1]
    assert "report.get(c.slug)?.reason === PORT_TAKEN_REASON" in script
    assert "taken >= PORT_TAKEN_MIN" in script
    assert 'taken + PORT_TAKEN_LINE + PORT_TAKEN_HINT : "";' in script
    assert "const PORT_TAKEN_MIN = 2;\n" in script
    assert PORT_TAKEN_MIN == 2
    at = script.index("taken >= PORT_TAKEN_MIN")
    assert script.index("const report = new Map(") < at < script.index("setTimeout(refreshCatalog")
    assert script.count("customFetch(") == 1
    assert "const PORT_TAKEN_LINE = " + json.dumps(PORT_TAKEN_LINE) + ";\n" in page


def test_the_page_copy_equals_the_supervisor_reason():
    """Fails if the page's reason copy drifts from the supervisor's port-taken reason."""
    assert PORT_TAKEN_REASON == REASON_PORT_TAKEN
    page = _get(build_app(SERVICES, SETTINGS))
    assert "const PORT_TAKEN_REASON = " + json.dumps(REASON_PORT_TAKEN) + ";\n" in page


def test_proxy_does_not_import_the_supervisor():
    """Fails if proxy.py imports portdeck.forward in any form."""
    source = Path(__file__).parent.parent / "src" / "portdeck" / "proxy.py"
    tree = ast.parse(source.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("portdeck.forward")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            assert not module.startswith("portdeck.forward")
            if module == "portdeck" or (node.level > 0 and module == ""):
                assert "forward" not in {alias.name for alias in node.names}
            if node.level > 0:
                assert not module.startswith("forward")


def test_the_renderer_requires_the_setting():
    """Fails if end_leftovers is not a keyword-only parameter without a default."""
    parameter = inspect.signature(_page).parameters["end_leftovers"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty


@pytest.mark.parametrize("live", [None, dict])
def test_the_first_render_carries_the_setting(live):
    """Fails if the first render names the setting when on, or omits it when off."""
    off = Settings(port=9123, registry_path=NOWHERE, up_end_leftovers=False)
    page = _get(build_app(SERVICES, off, live=live))
    assert NAMING in page
    assert "const PORT_TAKEN_HINT = " + json.dumps(PORT_TAKEN_HINT) + ";\n" in page
    on = Settings(port=9123, registry_path=NOWHERE, up_end_leftovers=True)
    page = _get(build_app(SERVICES, on, live=live))
    assert NAMING not in page
    assert 'const PORT_TAKEN_HINT = "";\n' in page


@pytest.mark.parametrize("end_leftovers", [False, True])
def test_the_root_re_render_carries_the_setting(end_leftovers):
    """Fails if the per-request re-render drops the setting."""
    settings = Settings(
        page_forward=True, up_end_leftovers=end_leftovers, port=9123, registry_path=NOWHERE
    )
    controls = (lambda s: None, lambda s: None)
    page = _get(build_app(SERVICES, settings, live=dict, page_forward=controls))
    assert 'data-action="start"' in page
    assert (NAMING in page) is not end_leftovers


@pytest.mark.parametrize("end_leftovers", [False, True])
def test_the_add_service_rebuild_carries_the_setting(tmp_path, end_leftovers):
    """Fails if the page rebuilt after an added service drops the setting."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    settings = Settings(
        port=9123, registry_path=path, page_add_service=True, up_end_leftovers=end_leftovers
    )
    client = _client(build_app(SERVICES, settings, services_file=path))
    headers = {"x-portdeck-token": _token(client.get("/").text), "x-portdeck-request": "1"}
    shown = client.post("/services/preview", headers=headers, json={"entry": ENTRY}).json()
    body = {"entry": ENTRY, "proof": shown["proof"]}
    assert client.post("/services/add", headers=headers, json=body).status_code == 200
    page = client.get("/").text
    assert '<td data-col="service" title="invented-new">invented-new</td>' in page
    assert (NAMING in page) is not end_leftovers


def test_the_up_page_is_still_the_gated_serve_page_with_the_setting_on(monkeypatch):
    """Fails if the setting makes the up page differ from the serve page by more than the gate."""
    monkeypatch.setattr(secrets, "token_urlsafe", lambda _: FIXED_TOKEN)
    settings = Settings(
        port=9123, registry_path=NOWHERE, refuse_not_forwarded=False, up_end_leftovers=True
    )
    serve = _get(build_app(SERVICES, settings))
    up = _get(build_app(SERVICES, settings, live=dict))
    assert up == _gate(serve)
