"""The read-only context-name listing, its route and its rule wording, in-process only; kubectl is
reached only through the one fake in tests/conftest.py."""

import ast
import subprocess
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli, forward
from portdeck.forward import REASON_CONTEXTS_FAILED, list_context_names
from portdeck.proxy import CONTEXTS_PATH, DISCOVERY_DENIED, NAMESPACES_PATH, build_app
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
LISTED = (["invented-ctx-east", "invented-ctx-both", "invented-prod-one", "invented other"], 0)
ALLOW = ("invented-ctx-east", "invented-ctx-both")
DENY = ("invented-ctx-both", "invented-prod-*")
ON = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    discovery_contexts=ALLOW,
    context_deny=DENY,
)
SECRET = "invented-secret-text"


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _app():
    return build_app(
        (),
        ON,
        list_contexts=list_context_names,
        list_services=lambda c, n: (),
        list_namespaces=lambda c: (),
    )


def _ask(app):
    client = _client(app)
    return client.get(CONTEXTS_PATH, headers={"x-portdeck-token": _token(client)})


def _flat(text: str) -> str:
    return " ".join(text.split())


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_DISCOVERY_CONTEXTS", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_ADD_SERVICE", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_answers_each_name_with_its_one_mark(runs, kubectl, monkeypatch):
    """Fails if a name is dropped, reordered, mismarked or answered with anything but its mark."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", ",".join(ALLOW))
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", ",".join(DENY))
    kubectl.respond("get-contexts", LISTED)
    assert _run("up") == 0
    response = _ask(runs[0])
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [
        {"name": "invented-ctx-east", "mark": "allowed"},
        {"name": "invented-ctx-both", "mark": "refused"},
        {"name": "invented-prod-one", "mark": "refused"},
        {"name": "invented other", "mark": "neither"},
    ]


def test_the_marks_agree_with_the_context_guard(kubectl):
    """Fails if a mark says allowed for a context the guard refuses, or the other way round."""
    kubectl.respond("get-contexts", LISTED)
    client = _client(_app())
    headers = {"x-portdeck-token": _token(client)}
    entries = client.get(CONTEXTS_PATH, headers=headers).json()
    assert [entry["name"] for entry in entries] == LISTED[0]
    answers = {
        entry["name"]: client.get(
            NAMESPACES_PATH, params={"context": entry["name"]}, headers=headers
        )
        for entry in entries
    }
    for entry in entries:
        assert (answers[entry["name"]].status_code == 200) == (entry["mark"] == "allowed")
    both = answers["invented-ctx-both"]
    assert (both.status_code, both.text) == (403, DISCOVERY_DENIED)


@pytest.mark.parametrize(
    ("with_token", "extra"),
    [
        (False, {}),
        (True, {"host": "invented.example"}),
        (True, {"sec-fetch-site": "cross-site"}),
    ],
)
def test_a_refused_request_starts_no_kubectl(kubectl, with_token, extra):
    """Fails if the route skips a request check, or runs kubectl before refusing."""
    client = _client(_app())
    headers = dict(extra)
    if with_token:
        headers["x-portdeck-token"] = _token(client)
    response = client.get(CONTEXTS_PATH, headers=headers)
    status = client.get("/status", headers=headers)
    assert response.status_code >= 400
    assert (response.status_code, response.text) == (status.status_code, status.text)
    assert kubectl.calls == []


@pytest.mark.parametrize(
    "entry",
    [([f"error: {SECRET}"], 1), FileNotFoundError(SECRET), PermissionError(SECRET)],
)
def test_each_failure_answers_one_fixed_line(kubectl, entry):
    """Fails if a failed listing answers anything but the fixed line, or shows kubectl text."""
    kubectl.respond("get-contexts", entry)
    response = _ask(_app())
    assert response.status_code == 502
    assert response.text == REASON_CONTEXTS_FAILED
    assert SECRET not in response.text


def test_a_listing_that_does_not_end_is_killed(kubectl, monkeypatch):
    """Fails if a hung kubectl is left running or its partial output is taken as the listing."""
    monkeypatch.setattr(forward, "CONTEXTS_TIMEOUT", 0.05)
    kubectl.respond_live("get-contexts", ["invented-ctx-east"])
    assert list_context_names() == REASON_CONTEXTS_FAILED
    assert kubectl.processes[0].signals == ["kill"]


def test_one_call_runs_exactly_the_names_only_command(kubectl):
    """Fails if the route runs any other kubectl command, or more than one."""
    kubectl.respond("get-contexts", LISTED)
    assert _ask(_app()).status_code == 200
    assert kubectl.calls == [["kubectl", "config", "get-contexts", "--output=name"]]
    assert all("view" not in argv for argv in kubectl.calls)


def test_kubectl_error_output_is_discarded(kubectl, monkeypatch):
    """Fails if kubectl's error output is merged into the listing, where a warning reads as a name."""
    recorded = []

    def start(argv, stderr=subprocess.STDOUT):
        recorded.append(stderr)
        return kubectl.start(argv, stderr=stderr)

    monkeypatch.setattr(forward, "_start", start)
    kubectl.respond("get-contexts", LISTED)
    assert list_context_names() == tuple(LISTED[0])
    assert recorded == [subprocess.DEVNULL]


def test_no_contexts_answers_an_empty_list(kubectl):
    """Fails if a kubeconfig with no contexts is answered as a failure."""
    kubectl.respond("get-contexts", ([], 0))
    response = _ask(_app())
    assert response.status_code == 200
    assert response.json() == []


def _names_a_context(argv: ast.List) -> bool:
    second = argv.elts[1] if len(argv.elts) > 1 else None
    if isinstance(second, ast.JoinedStr):
        first = second.values[0] if second.values else None
        return isinstance(first, ast.Constant) and first.value == "--context="
    return isinstance(second, ast.Constant) and second.value == "--context"


def test_only_the_context_listing_names_no_context():
    """Fails if any other kubectl command is built without its --context as the first argument."""
    tree = ast.parse(_read("src/portdeck/forward.py"))
    exempt = [
        function.name
        for function in tree.body
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(
            isinstance(node, ast.List)
            and node.elts
            and isinstance(node.elts[0], ast.Name)
            and node.elts[0].id == "KUBECTL"
            and not _names_a_context(node)
            for node in ast.walk(function)
        )
    ]
    assert exempt == ["contexts_argv"]


def test_up_serves_the_route_with_no_allow_list_and_serve_never_does(runs, kubectl):
    """Fails if `up` needs the allow-list to serve the route, `serve` has it, or a launch lists."""
    assert _run("up") == 0
    assert _run("serve") == 0
    up, serve = runs
    assert CONTEXTS_PATH in [r.path for r in up.routes]
    assert CONTEXTS_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []
    kubectl.respond("get-contexts", LISTED)
    assert _ask(up).status_code == 200


def test_the_design_states_the_listing_and_its_limits():
    """Fails if docs/DESIGN.md omits the route or its exception, or keeps the old never-list."""
    design = _flat(_read("docs/DESIGN.md"))
    assert (
        "Every `kubectl` call passes `--context` explicitly, except one: the read-only listing of"
        " context names, `kubectl config get-contexts --output=name`, which contacts no cluster."
    ) in design
    assert "`GET /discovery/contexts`" in design
    never = design.split("Never possible from the page:", 1)[1]
    assert "and the namespace listing above and the one context-name listing above" in never
    assert (
        "reading the kubeconfig or any credential, except the context names alone, through that"
        " one context-name listing"
    ) in never
    assert "reading the kubeconfig or any credential;" not in design


def test_the_readme_states_the_one_exception():
    """Fails if README.md still says every kubectl call names its context, with no exception."""
    readme = _read("README.md")
    assert (
        "every `kubectl` call names its context with `--context`, except the one read-only listing"
        " of context names, `kubectl config get-contexts --output=name`, which contacts no"
        " cluster;"
    ) in readme
    assert "names its context with `--context`;" not in readme
