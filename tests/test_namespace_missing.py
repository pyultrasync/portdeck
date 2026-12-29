"""A missing namespace answers one plain line, in-process only; kubectl is reached only through the
one fake in tests/conftest.py."""

from pathlib import Path

import pytest
from page_harness import run_page
from starlette.testclient import TestClient

from portdeck.forward import (
    NAMESPACE_NOT_FOUND,
    list_argv,
    list_service_names,
    namespace_exists_argv,
    namespace_readiness,
)
from portdeck.proxy import (
    DISCOVERY_NO_NAMESPACE,
    DISCOVERY_PATH,
    LISTING_NO_NAMESPACE,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=CONTEXTS)
CONTEXT = "invented-ctx-east"


def _client(app, host: str = "127.0.0.1") -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=(host, 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _list(client: TestClient, token: str, context: str = CONTEXT, namespace="demo"):
    return client.get(
        DISCOVERY_PATH,
        params={"context": context, "namespace": namespace},
        headers={"x-portdeck-token": token},
    )


def _empty(kubectl, namespace: str) -> None:
    kubectl.respond("services", ([f"No resources found in {namespace} namespace."], 0))


def _missing(kubectl) -> None:
    _empty(kubectl, "ghost")
    kubectl.respond("ghost", ([NAMESPACE_NOT_FOUND.format(namespace="ghost")], 1))


def _existing_empty(kubectl) -> None:
    _empty(kubectl, "demo")
    kubectl.respond("demo", (["namespace/demo"], 0))


def _route(**kwargs):
    client = _client(build_app((), ON, list_services=list_service_names, **kwargs))
    return client, _token(client)


def test_a_missing_namespace_is_the_fixed_reason(kubectl):
    """Fails if a missing namespace is not the fixed reason or its read lacks its context."""
    _missing(kubectl)
    assert list_service_names(CONTEXT, "ghost") == LISTING_NO_NAMESPACE
    assert kubectl.calls == [list_argv(CONTEXT, "ghost"), namespace_exists_argv(CONTEXT, "ghost")]
    assert kubectl.calls[1][1] == "--context=invented-ctx-east"
    assert not any(arg.startswith("--namespace") for arg in kubectl.calls[1])


def test_an_existing_empty_namespace_lists_no_names(kubectl):
    """Fails if an existing namespace with no services is not an empty listing."""
    _existing_empty(kubectl)
    assert list_service_names(CONTEXT, "demo") == ()


def test_a_namespace_with_services_makes_no_namespace_read(kubectl):
    """Fails if a non-empty listing runs a namespace read."""
    kubectl.respond("services", (["service/demo-orders"], 0))
    assert list_service_names(CONTEXT, "demo") == ("demo-orders",)
    assert kubectl.calls == [list_argv(CONTEXT, "demo")]


@pytest.mark.parametrize(
    "answer",
    [
        (['Error from server (Forbidden): namespaces "demo" is forbidden: invented'], 1),
        (["something else"], 1),
        ([NAMESPACE_NOT_FOUND.format(namespace="other")], 1),
        ([NAMESPACE_NOT_FOUND.format(namespace="demo")], 0),
        FileNotFoundError("kubectl"),
    ],
)
def test_any_other_namespace_answer_keeps_the_empty_list(kubectl, answer):
    """Fails if any answer but the exact NotFound with a non-zero exit is read as missing."""
    _empty(kubectl, "demo")
    kubectl.respond("demo", answer)
    assert list_service_names(CONTEXT, "demo") == ()


def test_the_route_answers_404_naming_the_namespace(kubectl):
    """Fails if the route does not answer a missing namespace with its one plain line."""
    _missing(kubectl)
    client, token = _route()
    response = _list(client, token, namespace="ghost")
    assert (response.status_code, response.text) == (404, 'namespace "ghost" does not exist')
    assert response.text == DISCOVERY_NO_NAMESPACE.format(namespace="ghost")
    for text in ("\n", "Error from server", "NotFound"):
        assert text not in response.text


def test_the_route_answers_an_existing_empty_namespace_as_an_empty_list(kubectl):
    """Fails if the route answers an existing empty namespace as anything but an empty list."""
    _existing_empty(kubectl)
    client, token = _route()
    response = _list(client, token)
    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["cache-control"] == "no-store"


def test_the_route_answers_listed_names_unchanged(kubectl):
    """Fails if the route changes a non-empty listing or reads the namespace for it."""
    kubectl.respond("services", (["service/demo-orders"], 0))
    client, token = _route()
    response = _list(client, token)
    assert response.status_code == 200
    assert response.json() == ["demo-orders"]
    assert kubectl.calls == [list_argv(CONTEXT, "demo")]


def test_a_missing_namespace_reads_no_readiness(kubectl):
    """Fails if a missing namespace runs any readiness read."""
    _missing(kubectl)
    client, token = _route(read_readiness=namespace_readiness)
    response = _list(client, token, namespace="ghost")
    assert response.status_code == 404
    assert kubectl.calls == [list_argv(CONTEXT, "ghost"), namespace_exists_argv(CONTEXT, "ghost")]


def _press(namespace: str) -> str:
    return (
        'document.getElementById("portdeck-listing-context").value = "invented-ctx-east";\n'
        f'document.getElementById("portdeck-listing-namespace").value = "{namespace}";\n'
        'await click(document.getElementById("portdeck-listing-run"));\n'
        'emit({answer: document.getElementById("portdeck-listing-answer").textContent,'
        ' rows: document.getElementById("portdeck-listing-rows").children.length});\n'
    )


def _page_routes(namespace: str, answer) -> dict:
    query = f"?context=invented-ctx-east&namespace={namespace}"
    return {"GET " + DISCOVERY_PATH + query: [answer]}


def test_the_page_shows_the_missing_namespace_line(kubectl):
    """Fails if the page does not show the missing-namespace line or records the listing."""
    app = build_app((), ON, list_services=lambda c, n: ())
    routes = _page_routes("ghost", [404, DISCOVERY_NO_NAMESPACE.format(namespace="ghost")])
    out = run_page(app, routes, _press("ghost"))
    assert out["result"] == {"answer": 'namespace "ghost" does not exist', "rows": 0}
    assert out["replaced"] == []


def test_the_page_shows_an_empty_namespace_as_empty(kubectl):
    """Fails if the page shows an existing empty namespace as anything but an empty listing."""
    app = build_app((), ON, list_services=lambda c, n: ())
    out = run_page(app, _page_routes("demo", [200, []]), _press("demo"))
    assert out["result"] == {"answer": "", "rows": 0}
    assert out["replaced"] == ["#context=invented-ctx-east&namespace=demo"]


def test_the_design_describes_the_missing_namespace(kubectl):
    """Fails if docs/DESIGN.md does not describe the missing-namespace answer and its read."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert 'answers 404 `namespace "{namespace}" does not exist`' in flat
    assert "its readiness reads and its namespace check" in flat
