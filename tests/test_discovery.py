"""The service listing and its page route, in-process only; kubectl is reached only through the
one fake in tests/conftest.py."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import (
    MISSING_CONTEXT_WORDING,
    REASON_BAD_NAMESPACE,
    REASON_LIST_FAILED,
    REASON_LIST_FORBIDDEN,
    REASON_LOGIN_EXPIRED,
    REASON_NO_CONTEXT,
    _missing_reason,
    list_argv,
    list_service_names,
)
from portdeck.proxy import (
    DISCOVERY_BAD_NAMESPACE,
    DISCOVERY_DENIED,
    DISCOVERY_NAMESPACE_NEEDED,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
    LISTING_NAMESPACE_NEEDED,
    build_app,
)
from portdeck.registry import dns_label
from portdeck.settings import Settings, SettingsError, load_settings

ROOT = Path(__file__).resolve().parent.parent
# Public source: https://github.com/kelseyhightower/kubernetes-the-hard-way/issues/804
FORBIDDEN_SAMPLE = 'Error from server (Forbidden): services is forbidden: User "admin" cannot list resource "services" in API group "" in the namespace "kube-system"'
# Public source: https://ralph.blog.imixs.com/2022/01/09/kubectl-get-nodes-error-you-must-be-logged-in-to-the-server/
LOGIN_SAMPLE = "error: You must be logged in to the server (Unauthorized)"
SENTINEL = "sentinel-kubectl-text-4b1d"
SENTINEL_LINE = f"W1209 00:00:00.000000 1 loader.go:1] {SENTINEL}"
GONE = 'error: context "invented-ctx-east" does not exist'
LISTED = (["service/demo-orders", "service/sample-billing"], 0)
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=CONTEXTS)


def _client(app, host: str = "127.0.0.1") -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=(host, 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _on_client(settings: Settings = ON) -> tuple[TestClient, str]:
    client = _client(build_app((), settings, list_services=list_service_names))
    return client, _token(client)


def _list(client: TestClient, token: str, context: str = "invented-ctx-east", namespace="demo"):
    return client.get(
        DISCOVERY_PATH,
        params={"context": context, "namespace": namespace},
        headers={"x-portdeck-token": token},
    )


def test_lists_the_service_names_with_an_explicit_context(kubectl):
    """Fails if the listing misreads kubectl's names or runs kubectl without its context."""
    kubectl.respond("services", LISTED)
    assert list_service_names("invented-ctx-east", "demo") == ("demo-orders", "sample-billing")
    assert kubectl.calls == [list_argv("invented-ctx-east", "demo")]
    assert kubectl.calls[0][1] == "--context=invented-ctx-east"


@pytest.mark.parametrize(
    "namespace", ["Demo", "demo/x", "demo x", "..", "a" * 64, "-demo", "demo-"]
)
def test_a_malformed_namespace_starts_no_kubectl(kubectl, namespace):
    """Fails if a namespace that is not a DNS label reaches kubectl."""
    assert list_service_names("invented-ctx-east", namespace) == REASON_BAD_NAMESPACE
    assert kubectl.calls == []
    assert dns_label("a" * 63) is True


@pytest.mark.parametrize("context", ["", "  "])
def test_a_blank_context_starts_no_kubectl(kubectl, context):
    """Fails if kubectl can run without a context named."""
    assert list_service_names(context, "demo") == REASON_NO_CONTEXT
    assert kubectl.calls == []


def test_a_forbidden_answer_is_one_fixed_reason(kubectl):
    """Fails if a forbidden answer is not the fixed reason or leaks kubectl text."""
    kubectl.respond("services", ([FORBIDDEN_SAMPLE], 1))
    result = list_service_names("invented-ctx-east", "demo")
    assert result == REASON_LIST_FORBIDDEN
    for text in [FORBIDDEN_SAMPLE, "admin", "kube-system"]:
        assert text not in result


def test_an_expired_login_is_one_fixed_reason(kubectl):
    """Fails if an expired login is not the fixed reason or leaks kubectl text."""
    kubectl.respond("services", ([LOGIN_SAMPLE], 1))
    result = list_service_names("invented-ctx-east", "demo")
    assert result == REASON_LOGIN_EXPIRED
    for text in [LOGIN_SAMPLE, "Unauthorized"]:
        assert text not in result


@pytest.mark.parametrize(
    "entry",
    [
        (["something else"], 1),
        (["something else"], 0),
        (["service/Bad_Name"], 0),
        FileNotFoundError("kubectl"),
    ],
)
def test_unrecognised_output_is_one_fixed_reason(kubectl, entry):
    """Fails if output the listing does not recognise is not the fixed failure reason."""
    kubectl.respond("services", entry)
    assert list_service_names("invented-ctx-east", "demo") == REASON_LIST_FAILED


def test_an_empty_namespace_lists_no_names(kubectl):
    """Fails if kubectl's no-resources line is not read as an empty listing."""
    kubectl.respond("services", (["No resources found in demo namespace."], 0))
    assert list_service_names("invented-ctx-east", "demo") == ()


def test_the_setting_is_blank_by_default_and_exact_names():
    """Fails if PORTDECK_DISCOVERY_CONTEXTS is not empty by default, untrimmed or accepts gaps."""
    assert load_settings({}).discovery_contexts == ()
    for raw in ["", "  "]:
        assert load_settings({"PORTDECK_DISCOVERY_CONTEXTS": raw}).discovery_contexts == ()
    assert load_settings({"PORTDECK_DISCOVERY_CONTEXTS": " a , b "}).discovery_contexts == (
        "a",
        "b",
    )
    with pytest.raises(SettingsError, match="^PORTDECK_DISCOVERY_CONTEXTS "):
        load_settings({"PORTDECK_DISCOVERY_CONTEXTS": "a,,b"})


def test_the_route_is_absent_unless_switched_on_and_given_a_lister(kubectl):
    """Fails if the route is served with the setting blank or with no lister injected."""
    app = build_app((), OFF, list_services=list_service_names)
    assert DISCOVERY_PATH not in [r.path for r in app.routes]
    client = _client(app)
    assert _list(client, _token(client)).status_code == 404
    assert kubectl.calls == []
    assert DISCOVERY_PATH not in [r.path for r in build_app((), ON).routes]


def test_a_context_off_the_allow_list_is_refused(kubectl):
    """Fails if a context not named in the allow-list reaches kubectl."""
    client, token = _on_client()
    response = _list(client, token, context="invented-ctx-north")
    assert (response.status_code, response.text) == (403, DISCOVERY_NOT_ALLOWED)
    assert kubectl.calls == []


def test_an_allowed_context_matching_the_deny_list_is_refused(kubectl):
    """Fails if the deny-list does not win over the allow-list."""
    client, token = _on_client(
        Settings(
            port=9123,
            registry_path=Path("/nonexistent"),
            context_deny=("*-west",),
            discovery_contexts=CONTEXTS,
        )
    )
    response = _list(client, token, context="invented-ctx-west")
    assert (response.status_code, response.text) == (403, DISCOVERY_DENIED)
    assert kubectl.calls == []


def test_a_malformed_namespace_is_refused_by_the_route(kubectl):
    """Fails if the route lets a namespace that is not a DNS label reach kubectl."""
    client, token = _on_client()
    response = _list(client, token, namespace="demo/x")
    assert (response.status_code, response.text) == (422, DISCOVERY_BAD_NAMESPACE)
    assert kubectl.calls == []


def test_an_allowed_request_answers_the_names(kubectl):
    """Fails if an allowed listing is not a no-store JSON list from exactly one kubectl call."""
    kubectl.respond("services", LISTED)
    client, token = _on_client()
    response = _list(client, token)
    assert response.status_code == 200
    assert response.json() == ["demo-orders", "sample-billing"]
    assert response.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in response.headers
    assert kubectl.calls == [list_argv("invented-ctx-east", "demo")]


@pytest.mark.parametrize(
    "client_host, extra",
    [
        ("127.0.0.1", {"x-portdeck-token": ""}),
        ("127.0.0.1", {"x-portdeck-token": "wrong"}),
        ("127.0.0.1", {"sec-fetch-site": "cross-site"}),
        ("127.0.0.1", {"host": "invented.example:9123"}),
        ("10.0.0.7", {}),
    ],
)
def test_the_route_passes_the_shared_request_checks(kubectl, client_host, extra):
    """Fails if the route refuses a page-origin failure other than /status does, or lists."""
    app = build_app((), ON, list_services=list_service_names)
    token = _token(_client(app))
    caller = _client(app, client_host)
    headers = {"x-portdeck-token": token} | extra
    listed = caller.get(
        DISCOVERY_PATH, params={"context": "invented-ctx-east", "namespace": "demo"}, headers=headers
    )
    status = caller.get("/status", headers=headers)
    assert listed.status_code == status.status_code == 403
    assert listed.text == status.text
    assert kubectl.calls == []


@pytest.mark.parametrize(
    "sample, reason",
    [(FORBIDDEN_SAMPLE, REASON_LIST_FORBIDDEN), (LOGIN_SAMPLE, REASON_LOGIN_EXPIRED)],
)
def test_a_kubectl_failure_answers_502_with_the_fixed_reason(kubectl, sample, reason):
    """Fails if a kubectl failure is not a 502 carrying only the fixed reason."""
    kubectl.respond("services", ([sample], 1))
    client, token = _on_client()
    response = _list(client, token)
    assert (response.status_code, response.text) == (502, reason)
    assert sample not in response.text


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
    """Fails if `up` does not serve the route with the setting set, or `serve` serves it."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", "invented-ctx-east")
    assert _run("up") == 0
    assert _run("serve") == 0
    up, serve = runs
    assert DISCOVERY_PATH in [r.path for r in up.routes]
    assert DISCOVERY_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def test_the_docs_describe_the_route_and_the_setting():
    """Fails if DESIGN.md or SETUP.md does not describe the listing and its setting."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "`PORTDECK_DISCOVERY_CONTEXTS` naming one or more contexts, `portdeck up` serves" in design
    assert "other than `port-forward` and the service listing above" in design
    assert "`PORTDECK_DISCOVERY_CONTEXTS`" in (ROOT / "docs" / "SETUP.md").read_text()


@pytest.mark.parametrize("namespace", ["", "  "])
def test_a_blank_namespace_is_needed_not_invalid(kubectl, namespace):
    """Fails if a blank namespace is called invalid, leaks kubectl text or reaches kubectl."""
    kubectl.respond("services", ([SENTINEL_LINE], 1))
    reason = list_service_names("invented-ctx-east", namespace)
    assert reason == LISTING_NAMESPACE_NEEDED
    assert reason != REASON_BAD_NAMESPACE
    assert "not a valid Kubernetes name" not in reason
    assert SENTINEL not in reason
    assert kubectl.calls == []


@pytest.mark.parametrize("namespace", ["", "  "])
def test_a_blank_namespace_is_needed_by_the_route(kubectl, namespace):
    """Fails if the route calls a blank namespace invalid or reaches kubectl for it."""
    kubectl.respond("services", ([SENTINEL_LINE], 1))
    client, token = _on_client()
    response = _list(client, token, namespace=namespace)
    assert (response.status_code, response.text) == (422, DISCOVERY_NAMESPACE_NEEDED)
    assert "not a valid Kubernetes name" not in response.text
    assert SENTINEL not in response.text
    assert kubectl.calls == []


def test_a_blank_context_and_namespace_names_the_context_first(kubectl):
    """Fails if a blank context with a blank namespace is not refused for its context first."""
    assert list_service_names("", "") == REASON_NO_CONTEXT
    assert kubectl.calls == []


def test_a_missing_context_gives_the_forward_reason(kubectl):
    """Fails if kubectl's missing-context line is not the forward path's reason for the context."""
    kubectl.respond("services", ([SENTINEL_LINE, GONE], 1))
    reason = list_service_names("invented-ctx-east", "demo")
    assert (
        reason
        == _missing_reason("", "invented-ctx-east")
        == MISSING_CONTEXT_WORDING.format(name="invented-ctx-east")
        == 'failed: context "invented-ctx-east" does not exist'
    )
    assert SENTINEL not in reason
    assert GONE not in reason
    assert kubectl.calls == [list_argv("invented-ctx-east", "demo")]


def test_a_missing_context_answers_502_by_the_route(kubectl):
    """Fails if the route does not answer 502 with the missing-context reason and no kubectl text."""
    kubectl.respond("services", ([SENTINEL_LINE, GONE], 1))
    client, token = _on_client()
    response = _list(client, token)
    assert (response.status_code, response.text) == (502, _missing_reason("", "invented-ctx-east"))
    assert SENTINEL not in response.text


@pytest.mark.parametrize(
    "entry",
    [([SENTINEL_LINE, 'error: context "invented-ctx-west" does not exist'], 1), ([GONE], 0)],
)
def test_another_context_or_a_zero_exit_is_the_fixed_reason(kubectl, entry):
    """Fails if a missing-context line for another context or with a zero exit is not the fixed reason."""
    kubectl.respond("services", entry)
    reason = list_service_names("invented-ctx-east", "demo")
    assert reason == REASON_LIST_FAILED
    assert SENTINEL not in reason
