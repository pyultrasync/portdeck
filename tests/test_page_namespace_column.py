"""The services table's namespace column comes first and shows each service's namespace, run
through tests/page_harness.py; kubectl is reached only through the one fake in
tests/conftest.py."""

import dataclasses
import html

import pytest
from page_harness import page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import CATALOG_COLUMNS, CATALOG_LABELS, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

TWINS = (
    Service(
        name="invented-orders",
        context="invented-ctx-east",
        namespace="invented-east",
        target="svc/invented-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="invented-orders",
        context="invented-ctx-east",
        namespace="invented-west",
        target="svc/invented-orders",
        remote_port=8080,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
)


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _serve(tmp_path, services=TWINS):
    return build_app(services, Settings(port=9123, registry_path=tmp_path / "services.toml"))


def _controls(tmp_path):
    settings = Settings(port=9123, registry_path=tmp_path / "services.toml", page_forward=True)
    return build_app(
        TWINS, settings, live=dict, page_forward=(lambda s: None, lambda s: None)
    )


def _add_app(tmp_path, controls):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    extra = {}
    if controls:
        extra = {"live": dict, "page_forward": (lambda s: None, lambda s: None)}
    settings = Settings(
        port=9123, registry_path=f, page_add_service=True, page_forward=controls
    )
    return build_app(TWINS, settings, services_file=f, **extra)


def test_namespace_is_the_first_named_column():
    """Fails if namespace is not the first column name and the first phone label."""
    assert CATALOG_COLUMNS[0] == "namespace"
    assert next(iter(CATALOG_LABELS)) == "namespace"
    assert CATALOG_LABELS["namespace"] == "namespace"


@pytest.mark.parametrize("make", [_serve, _controls], ids=("serve", "controls"))
def test_first_cell_of_every_row_is_its_namespace(kubectl, tmp_path, make):
    """Fails if a first-paint row does not open with its own service's namespace cell."""
    tree = page_tree(served_page(make(tmp_path)).text)
    catalog = next(
        e for e in _elements(tree)
        if e["tag"] == "section" and e["attrs"].get("id") == "portdeck-catalog"
    )
    first_head = next(e for e in _elements(catalog) if e["tag"] == "th")
    assert _text(first_head) == "namespace"
    tbody = next(e for e in _elements(catalog) if e["tag"] == "tbody")
    rows = [e for e in tbody["children"] if isinstance(e, dict) and e["tag"] == "tr"]
    for row, service in zip(rows, TWINS, strict=True):
        first = next(c for c in row["children"] if isinstance(c, dict) and c["tag"] == "td")
        assert first["attrs"].get("data-col") == "namespace"
        assert _text(first) == service.namespace
    assert kubectl.calls == []


@pytest.mark.parametrize("make", [_serve, _controls], ids=("serve", "controls"))
def test_namespace_cell_carries_its_phone_label(kubectl, tmp_path, make):
    """Fails if a namespace cell lacks its namespace phone label."""
    steps = (
        'emit($$("#portdeck-catalog tbody tr").map((row) =>'
        " row.querySelector('td[data-col=\"namespace\"]').getAttribute(\"data-label\")));\n"
    )
    out = run_page(make(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"] == ["namespace"] * 2


@pytest.mark.parametrize("controls", [False, True], ids=("serve", "controls"))
def test_a_page_added_row_shows_its_namespace(kubectl, tmp_path, controls):
    """Fails if a row the page adds does not show the entry's namespace in its namespace cell."""
    steps = (
        'addRow({namespace: "invented-west", name: "invented-new", environment: "dev"});\n'
        "emit(cellText(2, 'namespace'));\n"
    )
    out = run_page(_add_app(tmp_path, controls), {}, steps)
    assert out["result"] == "invented-west"


def test_namespace_cell_is_escaped(kubectl, tmp_path):
    """Fails if the namespace cell's text is not HTML-escaped on the served page."""
    ns = 'ns"<b>&'
    services = (dataclasses.replace(TWINS[0], namespace=ns),)
    page = served_page(_serve(tmp_path, services)).text
    shown = html.escape(ns)
    assert f'<td data-col="namespace" title="{shown}">{shown}</td>' in page
    assert ns not in page
