"""The namespace listing, its route and its page choices, in-process only; kubectl is reached only
through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import run_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import (
    REASON_LOGIN_EXPIRED,
    REASON_NAMESPACES_FAILED,
    REASON_NO_CONTEXT,
    list_namespace_names,
    list_service_names,
    namespaces_argv,
)
from portdeck.proxy import (
    CATALOG_BLANK,
    DISCOVERY_DENIED,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
    NAMESPACES_FORBIDDEN,
    NAMESPACES_LIST_ID,
    NAMESPACES_PATH,
    NAMESPACES_REFUSED,
    NAMESPACES_SCRIPT,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
LISTED = (["namespace/demo", "namespace/sample-team"], 0)
FORBIDDEN = (
    'Error from server (Forbidden): namespaces is forbidden: User "invented-user" cannot list'
    ' resource "namespaces" in API group "" at the cluster scope'
)
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=CONTEXTS)
CHOSEN = NAMESPACES_PATH + "?context=invented-ctx-west"
ROWS = '$$("#portdeck-listing-rows tr").map((r) => r.cells.map((c) => c.textContent))'
OPTIONS = '$$("#portdeck-listing-namespaces option").map((o) => o.getAttribute("value"))'
CHOOSE = 'await choose($("#portdeck-listing-context"), "invented-ctx-west");\n'


def _client(app, host: str = "127.0.0.1") -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=(host, 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _app(settings: Settings = ON):
    return build_app(
        (), settings, list_services=list_service_names, list_namespaces=list_namespace_names
    )


def _ask(settings: Settings = ON, context: str = "invented-ctx-east"):
    client = _client(_app(settings))
    return client.get(
        NAMESPACES_PATH, params={"context": context}, headers={"x-portdeck-token": _token(client)}
    )


def _page_app():
    return build_app((), ON, list_services=lambda c, n: (), list_namespaces=lambda c: ())


def test_lists_the_namespace_names_with_an_explicit_context(kubectl):
    """Fails if the listing misreads kubectl's names or runs kubectl without its context."""
    kubectl.respond("namespaces", LISTED)
    assert list_namespace_names("invented-ctx-east") == ("demo", "sample-team")
    assert kubectl.calls == [namespaces_argv("invented-ctx-east")]
    assert kubectl.calls[0][1] == "--context=invented-ctx-east"
    assert "--all-namespaces" not in kubectl.calls[0]


@pytest.mark.parametrize("context", ["", "  "])
def test_a_blank_context_starts_no_kubectl(kubectl, context):
    """Fails if a blank context reaches kubectl."""
    assert list_namespace_names(context) == REASON_NO_CONTEXT
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (([FORBIDDEN], 1), NAMESPACES_FORBIDDEN),
        (None, REASON_LOGIN_EXPIRED),
        ((["garbage"], 0), REASON_NAMESPACES_FAILED),
        ((["namespace/demo"], 1), REASON_NAMESPACES_FAILED),
        (OSError(), REASON_NAMESPACES_FAILED),
    ],
)
def test_each_failure_gives_one_fixed_reason(kubectl, entry, reason):
    """Fails if a failed listing gives anything but its one fixed reason, or kubectl text."""
    if entry is not None:
        kubectl.respond("namespaces", entry)
    result = list_namespace_names("invented-ctx-east")
    assert result == reason
    assert FORBIDDEN not in result


def test_the_route_answers_the_names_for_an_allowed_context(kubectl):
    """Fails if the route does not answer the listed names, uncached, for an allowed context."""
    kubectl.respond("namespaces", LISTED)
    response = _ask()
    assert response.status_code == 200
    assert response.json() == ["demo", "sample-team"]
    assert response.headers["cache-control"] == "no-store"
    assert kubectl.calls == [namespaces_argv("invented-ctx-east")]


def test_an_unlisted_context_is_refused_before_kubectl(kubectl):
    """Fails if a context not named in the setting is listed or refused differently."""
    response = _ask(context="invented-ctx-north")
    assert (response.status_code, response.text) == (403, DISCOVERY_NOT_ALLOWED)
    assert kubectl.calls == []


def test_a_denied_context_is_refused_before_kubectl(kubectl):
    """Fails if a context matching the deny-list reaches kubectl."""
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        discovery_contexts=CONTEXTS,
        context_deny=("invented-ctx-west",),
    )
    response = _ask(settings, context="invented-ctx-west")
    assert (response.status_code, response.text) == (403, DISCOVERY_DENIED)
    assert kubectl.calls == []


def test_a_cluster_refusal_is_a_distinct_answer(kubectl):
    """Fails if a forbidden listing is not its own 403 line, or leaks kubectl text."""
    kubectl.respond("namespaces", ([FORBIDDEN], 1))
    response = _ask()
    assert (response.status_code, response.text) == (403, NAMESPACES_REFUSED)
    assert response.text not in {DISCOVERY_NOT_ALLOWED, DISCOVERY_DENIED}
    assert FORBIDDEN not in response.text


def test_other_failures_answer_502(kubectl):
    """Fails if an expired login or unrecognised output answers other than 502 with its reason."""
    response = _ask()
    assert (response.status_code, response.text) == (502, REASON_LOGIN_EXPIRED)
    kubectl.respond("namespaces", (["garbage"], 0))
    response = _ask()
    assert (response.status_code, response.text) == (502, REASON_NAMESPACES_FAILED)


def test_the_route_shares_the_request_checks(kubectl):
    """Fails if a tokenless request is answered differently from the service listing's."""
    client = _client(_app())
    mine = client.get(NAMESPACES_PATH, params={"context": "invented-ctx-east"})
    theirs = client.get(
        DISCOVERY_PATH, params={"context": "invented-ctx-east", "namespace": "demo"}
    )
    assert (mine.status_code, mine.text) == (theirs.status_code, theirs.text)
    assert kubectl.calls == []


def test_the_route_is_not_served_without_a_lister_or_contexts(kubectl):
    """Fails if the route is served without both a lister and a listing context."""
    off = Settings(port=9123, registry_path=Path("/nonexistent"))
    for app in (
        build_app((), ON, list_services=list_service_names),
        build_app((), off, list_namespaces=list_namespace_names),
    ):
        client = _client(app)
        response = client.get(
            NAMESPACES_PATH,
            params={"context": "invented-ctx-east"},
            headers={"x-portdeck-token": _token(client)},
        )
        assert (response.status_code, response.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert kubectl.calls == []


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_ADD_SERVICE", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_serves_the_route_and_serve_never_does(runs, kubectl, monkeypatch):
    """Fails if `up` does not serve the namespace route with the setting set, or `serve` does."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", "invented-ctx-east")
    assert _run("up") == 0
    assert _run("serve") == 0
    up, serve = runs
    assert NAMESPACES_PATH in [r.path for r in up.routes]
    assert NAMESPACES_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def test_choosing_a_context_fills_the_namespace_choices(kubectl):
    """Fails if choosing a context does not request its namespaces and offer them as choices."""
    routes = {"GET " + CHOSEN: [[200, ["demo", "sample-team"]]]}
    steps = CHOOSE + (
        "emit({options: " + OPTIONS + ","
        ' list: $("#portdeck-listing-namespace").getAttribute("list"),'
        ' answer: $("#portdeck-listing-answer").textContent});\n'
    )
    out = run_page(_page_app(), routes, steps)
    calls = out["calls"]
    assert [(c["method"], c["path"]) for c in calls] == [("GET", CHOSEN)]
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in calls)
    assert out["result"]["options"] == ["demo", "sample-team"]
    assert out["result"]["list"] == NAMESPACES_LIST_ID
    assert out["result"]["answer"] == ""
    assert out["errors"] == []
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_refusal_keeps_the_typed_namespace_usable(kubectl):
    """Fails if a refused namespace listing is not shown or stops a typed namespace listing."""
    listed = DISCOVERY_PATH + "?context=invented-ctx-west&namespace=demo"
    routes = {
        "GET " + CHOSEN: [[403, NAMESPACES_REFUSED]],
        "GET " + listed: [[200, ["demo-orders"]]],
    }
    steps = CHOOSE + (
        'const refused = $("#portdeck-listing-answer").textContent;\n'
        "const options = " + OPTIONS + ";\n"
        '$("#portdeck-listing-namespace").value = "demo";\n'
        'await click($("#portdeck-listing-run"));\n'
        "emit({refused, options, rows: " + ROWS + "});\n"
    )
    out = run_page(_page_app(), routes, steps)
    assert out["result"]["refused"] == NAMESPACES_REFUSED
    assert out["result"]["options"] == []
    assert out["result"]["rows"] == [["demo-orders", CATALOG_BLANK]]
    assert [(c["method"], c["path"]) for c in out["calls"]] == [("GET", CHOSEN), ("GET", listed)]
    assert kubectl.calls == []


def test_a_load_makes_no_namespace_request(kubectl):
    """Fails if loading the page requests the namespace listing."""
    out = run_page(_page_app(), {}, "await settle();\nemit(null);\n")
    assert out["calls"] == []
    assert out["errors"] == []
    assert kubectl.calls == []


def test_the_page_without_the_route_carries_no_namespace_code(kubectl):
    """Fails if a page whose app serves no namespace route carries the namespace script."""
    text = _client(build_app((), ON, list_services=lambda c, n: ())).get("/").text
    assert "portdeck-namespaces-script" not in text
    assert NAMESPACES_PATH not in text
    assert kubectl.calls == []


def test_the_script_writes_text_only_through_custom_fetch():
    """Fails if the namespace script writes markup, names another origin or skips customFetch."""
    script = NAMESPACES_SCRIPT
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in script
    assert "http" not in script
    assert "//" not in script
    assert script.lower().count("fetch(") == 1
    assert script.count("customFetch(") == 1
    assert json.dumps(NAMESPACES_PATH) in script


def test_the_design_describes_the_namespace_listing():
    """Fails if docs/DESIGN.md does not describe the namespace listing and its refusal."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "`GET /discovery/namespaces?context={context}`" in design
    assert "`kubectl get namespaces --output=name`" in design
    assert NAMESPACES_REFUSED in design
    assert "its namespace check) and the namespace listing above" in design
    assert "no namespaces, no contexts" not in design
