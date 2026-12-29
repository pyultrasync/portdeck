"""The readiness reader and its listing entries, in-process only; kubectl is reached only
through the one fake in tests/conftest.py."""

import inspect
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import forward
from portdeck.forward import (
    REASON_BAD_NAMESPACE,
    REASON_BAD_SERVICE,
    REASON_LOGIN_EXPIRED,
    REASON_NO_CONTEXT,
    REASON_READINESS_FAILED,
    REASON_READINESS_FORBIDDEN,
    list_argv,
    list_service_names,
    namespace_exists_argv,
    namespace_readiness,
    namespace_services_argv,
    namespace_slices_argv,
    service_argv,
    service_readiness,
    slices_argv,
)
from portdeck.proxy import DISCOVERY_PATH, READINESS_STATES, build_app
from portdeck.settings import Settings

CONTEXT = "invented-ctx-east"
NAMESPACE = "demo"
NAME = "demo-orders"
# Public source: https://github.com/kelseyhightower/kubernetes-the-hard-way/issues/804
FORBIDDEN_SAMPLE = 'Error from server (Forbidden): services is forbidden: User "admin" cannot list resource "services" in API group "" in the namespace "kube-system"'
# Public source: https://ralph.blog.imixs.com/2022/01/09/kubectl-get-nodes-error-you-must-be-logged-in-to-the-server/
LOGIN_SAMPLE = "error: You must be logged in to the server (Unauthorized)"
LEAK = "PORTDECK-LEAK-7f3a secret-host.invented"
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=(CONTEXT,))
OFF = Settings(port=9123, registry_path=Path("/nonexistent"))


def _service(name: str, cluster_ip: str) -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "spec": {
            "clusterIP": cluster_ip,
            "ports": [{"port": 80, "protocol": "TCP", "targetPort": 9376}],
            "selector": {"app.kubernetes.io/name": name},
            "type": "ClusterIP",
        },
    }


def _slices(endpoints) -> dict:
    return {
        "apiVersion": "v1",
        "items": [
            {
                "addressType": "IPv4",
                "apiVersion": "discovery.k8s.io/v1",
                "endpoints": endpoints,
                "kind": "EndpointSlice",
                "metadata": {
                    "labels": {"kubernetes.io/service-name": NAME},
                    "name": f"{NAME}-abc",
                },
                "ports": [{"name": "http", "port": 80, "protocol": "TCP"}],
            }
        ],
        "kind": "List",
        "metadata": {"resourceVersion": ""},
    }


def _endpoint(conditions) -> dict:
    endpoint = {"addresses": ["10.1.2.3"], "nodeName": "node-1"}
    if conditions is not None:
        endpoint["conditions"] = conditions
    return endpoint


# Public source: https://kubernetes.io/docs/concepts/services-networking/service/; names replaced with invented ones
SERVICE_CLUSTER_IP = _service(NAME, "10.96.0.12")
# Public source: https://kubernetes.io/docs/concepts/services-networking/service/#headless-services; names replaced with invented ones
SERVICE_HEADLESS = _service(NAME, "None")
# Public source: https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/; names replaced with invented ones
SLICES_READY = _slices([_endpoint({"ready": True, "serving": True, "terminating": False})])
# Public source: https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/; names replaced with invented ones
SLICES_NOT_READY = _slices([_endpoint({"ready": False, "serving": False, "terminating": False})])
# Public source: https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/; names replaced with invented ones
SLICES_EMPTY = {"apiVersion": "v1", "items": [], "kind": "List", "metadata": {"resourceVersion": ""}}
# Public source: https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/; names replaced with invented ones
SLICES_NULL_ENDPOINTS = _slices(None)


def _reply(sample) -> tuple[list[str], int]:
    return json.dumps(sample, indent=4).splitlines(), 0


def _service_key(name: str = NAME) -> str:
    return service_argv(CONTEXT, NAMESPACE, name)[-2]


def _slices_key(name: str = NAME) -> str:
    return slices_argv(CONTEXT, NAMESPACE, name)[-2]


def _read(name: str = NAME) -> str:
    return service_readiness(CONTEXT, NAMESPACE, name)


def test_a_cluster_ip_service_with_a_ready_endpoint_is_ready(kubectl):
    """Fails if a ready endpoint is misread or a call runs without its explicit context."""
    kubectl.respond(_service_key(), _reply(SERVICE_CLUSTER_IP))
    kubectl.respond(_slices_key(), _reply(SLICES_READY))
    assert _read() == "ready"
    assert kubectl.calls == [
        service_argv(CONTEXT, NAMESPACE, NAME),
        slices_argv(CONTEXT, NAMESPACE, NAME),
    ]
    assert all(argv[1] == f"--context={CONTEXT}" for argv in kubectl.calls)


@pytest.mark.parametrize("slices", [SLICES_NOT_READY, SLICES_EMPTY, SLICES_NULL_ENDPOINTS])
def test_no_ready_endpoint_is_no_ready_pods(kubectl, slices):
    """Fails if not-ready, empty or null endpoints are read as ready."""
    kubectl.respond(_service_key(), _reply(SERVICE_CLUSTER_IP))
    kubectl.respond(_slices_key(), _reply(slices))
    assert _read() == "no-ready-pods"


def test_a_headless_service_is_headless_with_one_call(kubectl):
    """Fails if headless is not decided first or the slices are still read."""
    kubectl.respond(_service_key(), _reply(SERVICE_HEADLESS))
    kubectl.respond(_slices_key(), _reply(SLICES_READY))
    assert _read() == "headless"
    assert kubectl.calls == [service_argv(CONTEXT, NAMESPACE, NAME)]


@pytest.mark.parametrize("conditions", [None, {}, {"serving": True}])
def test_an_absent_ready_condition_means_ready(kubectl, conditions):
    """Fails if the discovery.k8s.io/v1 rule that a nil ready means ready is broken."""
    kubectl.respond(_service_key(), _reply(SERVICE_CLUSTER_IP))
    kubectl.respond(_slices_key(), _reply(_slices([_endpoint(conditions)])))
    assert _read() == "ready"


@pytest.mark.parametrize(
    ("context", "namespace", "name", "reason"),
    [
        ("", NAMESPACE, NAME, REASON_NO_CONTEXT),
        ("  ", NAMESPACE, NAME, REASON_NO_CONTEXT),
        (CONTEXT, "demo/x", NAME, REASON_BAD_NAMESPACE),
        (CONTEXT, NAMESPACE, "Bad_Name", REASON_BAD_SERVICE),
        (CONTEXT, NAMESPACE, "", REASON_BAD_SERVICE),
        (CONTEXT, NAMESPACE, "-x", REASON_BAD_SERVICE),
    ],
)
def test_a_refused_input_starts_no_kubectl(kubectl, context, namespace, name, reason):
    """Fails if a blank context, malformed namespace or malformed name reaches kubectl."""
    assert service_readiness(context, namespace, name) == reason
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        ([LEAK], REASON_READINESS_FAILED),
        ([FORBIDDEN_SAMPLE], REASON_READINESS_FORBIDDEN),
        ([LOGIN_SAMPLE], REASON_LOGIN_EXPIRED),
    ],
)
@pytest.mark.parametrize("failing", ["service", "slices"])
def test_a_failing_read_gives_a_fixed_reason_and_no_kubectl_text(kubectl, lines, reason, failing):
    """Fails if a failing read is misclassified or any kubectl text reaches the result."""
    if failing == "service":
        kubectl.respond(_service_key(), (lines, 1))
    else:
        kubectl.respond(_service_key(), _reply(SERVICE_CLUSTER_IP))
        kubectl.respond(_slices_key(), (lines, 1))
    result = _read()
    assert result == reason
    for fragment in ("PORTDECK-LEAK-7f3a", "secret-host", "admin", "Unauthorized"):
        assert fragment not in result


@pytest.mark.parametrize(
    ("service", "slices"),
    [
        ((["not json at all"], 0), None),
        (_reply([SERVICE_CLUSTER_IP]), None),
        (_reply({**SERVICE_CLUSTER_IP, "kind": "Pod"}), None),
        (_reply({**SERVICE_CLUSTER_IP, "spec": ["clusterIP"]}), None),
        (_reply(SERVICE_CLUSTER_IP), _reply({**SLICES_EMPTY, "items": {}})),
        (_reply(SERVICE_CLUSTER_IP), _reply(_slices({"addresses": ["10.1.2.3"]}))),
        (_reply(SERVICE_CLUSTER_IP), _reply(_slices([_endpoint(["ready"])]))),
        (FileNotFoundError("kubectl"), None),
    ],
)
def test_an_unexpected_answer_gives_the_failed_reason(kubectl, service, slices):
    """Fails if an answer of the wrong shape is read as a state."""
    kubectl.respond(_service_key(), service)
    if slices is not None:
        kubectl.respond(_slices_key(), slices)
    assert _read() == REASON_READINESS_FAILED


def test_the_states_and_reasons_are_fixed_and_disjoint():
    """Fails if a state or a reason changes, or a reason could be read as a state."""
    assert READINESS_STATES == ("ready", "no-ready-pods", "headless")
    reasons = {
        REASON_BAD_SERVICE,
        REASON_READINESS_FORBIDDEN,
        REASON_READINESS_FAILED,
        REASON_LOGIN_EXPIRED,
        REASON_NO_CONTEXT,
        REASON_BAD_NAMESPACE,
    }
    assert reasons.isdisjoint(READINESS_STATES)
    assert REASON_BAD_SERVICE == "service name is not a valid Kubernetes name"
    assert REASON_READINESS_FORBIDDEN == "kubectl was forbidden to read readiness"
    assert REASON_READINESS_FAILED == "kubectl could not read readiness"
    assert forward.REASON_READINESS_FAILED not in forward.LIVE_REASONS


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _list(client: TestClient, context: str = CONTEXT):
    return client.get(
        DISCOVERY_PATH,
        params={"context": context, "namespace": NAMESPACE},
        headers={"x-portdeck-token": _token(client)},
    )


def test_the_route_answers_each_name_with_its_readiness(kubectl):
    """Fails if one failing read blanks the list, or its kubectl text reaches the answer."""
    names = ["demo-orders", "sample-billing", "headless-svc"]
    kubectl.respond("services", ([f"service/{n}" for n in names], 0))
    kubectl.respond(
        "service",
        _reply(
            {
                "apiVersion": "v1",
                "kind": "List",
                "items": [
                    SERVICE_CLUSTER_IP,
                    {**_service("sample-billing", "10.96.0.13"), "spec": [LEAK]},
                    _service("headless-svc", "None"),
                ],
            }
        ),
    )
    kubectl.respond("endpointslices", _reply(SLICES_READY))
    client = _client(
        build_app((), ON, list_services=list_service_names, read_readiness=namespace_readiness)
    )
    response = _list(client)
    assert response.status_code == 200
    assert response.json() == [
        {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": False},
        {"name": "sample-billing", "readiness": None, "reason": REASON_READINESS_FAILED,
         "registered": False},
        {"name": "headless-svc", "readiness": "headless", "reason": None, "registered": False},
    ]
    assert LEAK not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert kubectl.calls == [
        list_argv(CONTEXT, NAMESPACE),
        namespace_services_argv(CONTEXT, NAMESPACE),
        namespace_slices_argv(CONTEXT, NAMESPACE),
    ]


def test_the_route_without_a_reader_answers_names_only(kubectl):
    """Fails if the names-only answer changes when no reader is given."""
    kubectl.respond("services", (["service/demo-orders"], 0))
    response = _list(_client(build_app((), ON, list_services=list_service_names)))
    assert response.json() == ["demo-orders"]
    assert kubectl.calls == [list_argv(CONTEXT, NAMESPACE)]


def test_a_refused_route_reads_no_readiness(kubectl):
    """Fails if readiness is read for a context off the allow-list."""
    reads = []
    app = build_app(
        (),
        ON,
        list_services=list_service_names,
        read_readiness=lambda *args: reads.append(args) or "ready",
    )
    response = _list(_client(app), context="invented-ctx-west")
    assert response.status_code == 403
    assert kubectl.calls == []
    assert reads == []


def test_with_the_setting_blank_the_route_is_absent(kubectl):
    """Fails if the readiness reads ride anything but the default-off discovery setting."""
    app = build_app((), OFF, list_services=list_service_names, read_readiness=service_readiness)
    assert _list(_client(app)).status_code == 404
    assert kubectl.calls == []


def test_the_reader_defaults_to_none():
    """Fails if build_app reads readiness unless a reader is passed."""
    assert inspect.signature(build_app).parameters["read_readiness"].default is None


def _items(items) -> dict:
    return {"apiVersion": "v1", "items": items, "kind": "List", "metadata": {"resourceVersion": ""}}


def _labeled(name: str, endpoints) -> dict:
    return {
        "addressType": "IPv4",
        "apiVersion": "discovery.k8s.io/v1",
        "endpoints": endpoints,
        "kind": "EndpointSlice",
        "metadata": {
            "labels": {"kubernetes.io/service-name": name},
            "name": f"{name}-abc",
        },
        "ports": [{"name": "http", "port": 80, "protocol": "TCP"}],
    }


NOT_FOUND = 'Error from server (NotFound): services "{name}" not found'
FIXED_READS = 3
READY = _endpoint({"ready": True, "serving": True, "terminating": False})
NOT_READY = _endpoint({"ready": False, "serving": False, "terminating": False})
CASES = [
    ("svc-ready", _service("svc-ready", "10.96.0.21"), [_labeled("svc-ready", [READY])], "ready"),
    (
        "svc-not-ready",
        _service("svc-not-ready", "10.96.0.22"),
        [_labeled("svc-not-ready", [NOT_READY])],
        "no-ready-pods",
    ),
    ("svc-empty", _service("svc-empty", "10.96.0.23"), [], "no-ready-pods"),
    (
        "svc-null",
        _service("svc-null", "10.96.0.24"),
        [_labeled("svc-null", None)],
        "no-ready-pods",
    ),
    (
        "svc-absent-ready",
        _service("svc-absent-ready", "10.96.0.25"),
        [_labeled("svc-absent-ready", [_endpoint(None)])],
        "ready",
    ),
    (
        "svc-two-slices",
        _service("svc-two-slices", "10.96.0.26"),
        [_labeled("svc-two-slices", [NOT_READY]), _labeled("svc-two-slices", [READY])],
        "ready",
    ),
    (
        "svc-headless",
        _service("svc-headless", "None"),
        [_labeled("svc-headless", [READY])],
        "headless",
    ),
    (
        "svc-pod",
        {**_service("svc-pod", "10.96.0.27"), "kind": "Pod"},
        [_labeled("svc-pod", [READY])],
        REASON_READINESS_FAILED,
    ),
    (
        "svc-bad-spec",
        {**_service("svc-bad-spec", "10.96.0.28"), "spec": []},
        [_labeled("svc-bad-spec", [READY])],
        REASON_READINESS_FAILED,
    ),
    (
        "svc-bad-endpoints",
        _service("svc-bad-endpoints", "10.96.0.29"),
        [_labeled("svc-bad-endpoints", {"addresses": ["10.1.2.3"]})],
        REASON_READINESS_FAILED,
    ),
    ("svc-missing", None, [_labeled("svc-missing", [READY])], REASON_READINESS_FAILED),
]


def test_namespace_readiness_matches_the_per_service_reader(kubectl):
    """Fails if the namespace-wide reader answers any service differently from the per-service
    reader on the same data."""
    names = tuple(name for name, _, _, _ in CASES)
    for name, item, slices, _ in CASES:
        found = _reply(item) if item is not None else ([NOT_FOUND.format(name=name)], 1)
        kubectl.respond(_service_key(name), found)
        kubectl.respond(_slices_key(name), _reply(_items(slices)))
    old = [service_readiness(CONTEXT, NAMESPACE, name) for name in names]
    kubectl.respond("service", _reply(_items([i for _, i, _, _ in CASES if i is not None])))
    every_slice = [s for _, _, slices, _ in CASES for s in slices]
    kubectl.respond(
        "endpointslices",
        _reply(_items([*every_slice, _labeled("other-svc", {"addresses": ["10.1.2.4"]})])),
    )
    new = namespace_readiness(CONTEXT, NAMESPACE, names)
    assert new == tuple(old) == tuple(expected for _, _, _, expected in CASES)


def test_the_listing_makes_the_same_fixed_reads_for_2_and_30_services(kubectl):
    """Fails if the number of kubectl reads per listing grows with the number of services, or a
    read leaves its explicit context and namespace."""
    counts = []
    for n in (2, 30):
        names = [f"demo-svc-{i}" for i in range(n)]
        kubectl.respond("services", ([f"service/{name}" for name in names], 0))
        kubectl.respond(
            "service", _reply(_items([_service(name, "10.96.1.1") for name in names]))
        )
        kubectl.respond(
            "endpointslices", _reply(_items([_labeled(name, [READY]) for name in names]))
        )
        kubectl.calls.clear()
        client = _client(
            build_app((), ON, list_services=list_service_names, read_readiness=namespace_readiness)
        )
        response = _list(client)
        assert response.status_code == 200
        assert [entry["readiness"] for entry in response.json()] == ["ready"] * n
        counts.append(len(kubectl.calls))
        for argv in kubectl.calls:
            assert argv[1] == f"--context={CONTEXT}"
            assert argv[2] == f"--namespace={NAMESPACE}"
            assert argv[4] == "get"
            assert argv[5] in ("services", "service", "endpointslices")
            assert "--all-namespaces" not in argv and "-A" not in argv
    assert counts == [FIXED_READS, FIXED_READS]
    design = Path(__file__).parents[1].joinpath("docs", "DESIGN.md").read_text()
    assert "a fixed three `kubectl` reads per listing" in " ".join(design.split())


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        ([LEAK], REASON_READINESS_FAILED),
        ([FORBIDDEN_SAMPLE], REASON_READINESS_FORBIDDEN),
        ([LOGIN_SAMPLE], REASON_LOGIN_EXPIRED),
    ],
)
@pytest.mark.parametrize("failing", ["service", "endpointslices"])
def test_a_failing_namespace_read_still_lists_every_name(kubectl, lines, reason, failing):
    """Fails if a failing namespace-wide read blanks the list, reaches a service that did not
    need it, or lets kubectl text into the answer."""
    names = ["demo-orders", "headless-svc", "sample-billing"]
    kubectl.respond("services", ([f"service/{name}" for name in names], 0))
    services = [
        _service("demo-orders", "10.96.0.12"),
        _service("headless-svc", "None"),
        _service("sample-billing", "10.96.0.13"),
    ]
    kubectl.respond("service", _reply(_items(services)))
    kubectl.respond(
        "endpointslices",
        _reply(_items([_labeled("demo-orders", [READY]), _labeled("sample-billing", [READY])])),
    )
    kubectl.respond(failing, (lines, 1))
    client = _client(
        build_app((), ON, list_services=list_service_names, read_readiness=namespace_readiness)
    )
    response = _list(client)
    assert response.status_code == 200
    failed = {"readiness": None, "reason": reason, "registered": False}
    if failing == "service":
        assert response.json() == [{"name": name, **failed} for name in names]
        assert kubectl.calls == [
            list_argv(CONTEXT, NAMESPACE),
            namespace_services_argv(CONTEXT, NAMESPACE),
        ]
    else:
        assert response.json() == [
            {"name": "demo-orders", **failed},
            {"name": "headless-svc", "readiness": "headless", "reason": None, "registered": False},
            {"name": "sample-billing", **failed},
        ]
    for text in ("PORTDECK-LEAK-7f3a", "secret-host", "admin", "Unauthorized"):
        assert text not in response.text


def test_fewer_reads_only_when_not_needed(kubectl):
    """Fails if a read runs that no listed service needs, or input refused before kubectl
    reaches it."""
    names = ["headless-a", "headless-b"]
    kubectl.respond("services", ([f"service/{name}" for name in names], 0))
    kubectl.respond("service", _reply(_items([_service(name, "None") for name in names])))
    client = _client(
        build_app((), ON, list_services=list_service_names, read_readiness=namespace_readiness)
    )
    response = _list(client)
    assert [entry["readiness"] for entry in response.json()] == ["headless", "headless"]
    assert kubectl.calls == [
        list_argv(CONTEXT, NAMESPACE),
        namespace_services_argv(CONTEXT, NAMESPACE),
    ]

    kubectl.calls.clear()
    kubectl.respond("services", ([f"No resources found in {NAMESPACE} namespace."], 0))
    response = _list(client)
    assert response.json() == []
    assert kubectl.calls == [
        list_argv(CONTEXT, NAMESPACE),
        namespace_exists_argv(CONTEXT, NAMESPACE),
    ]

    kubectl.calls.clear()
    assert namespace_readiness(CONTEXT, NAMESPACE, ()) == ()
    assert kubectl.calls == []

    assert namespace_readiness("", NAMESPACE, ("a",)) == (REASON_NO_CONTEXT,)
    assert kubectl.calls == []
    assert namespace_readiness(CONTEXT, NAMESPACE, ("Bad_Name",)) == (REASON_BAD_SERVICE,)
    assert kubectl.calls == []


def test_the_route_reads_readiness_once_per_listing(kubectl):
    """Fails if the route calls the reader per name instead of once with every listed name."""
    kubectl.respond("services", (["service/demo-orders", "service/sample-billing"], 0))
    seen = []
    app = build_app(
        (),
        ON,
        list_services=list_service_names,
        read_readiness=lambda c, n, names: seen.append(names) or tuple("ready" for _ in names),
    )
    assert _list(_client(app)).status_code == 200
    assert seen == [("demo-orders", "sample-billing")]


def test_no_reason_is_added():
    """Fails if a REASON_* constant is added or removed, or the per-service selector changes."""
    assert sorted(n for n in vars(forward) if n.startswith("REASON_")) == sorted(
        [
            "REASON_ANSWERED",
            "REASON_BAD_NAMESPACE",
            "REASON_BAD_SERVICE",
            "REASON_CONTEXTS_FAILED",
            "REASON_DENIED",
            "REASON_EXITED",
            "REASON_FORWARDING",
            "REASON_LAUNCHING",
            "REASON_LISTED_FAILED",
            "REASON_LISTED_FORBIDDEN",
            "REASON_LISTED_TIMEOUT",
            "REASON_LIST_FAILED",
            "REASON_LIST_FORBIDDEN",
            "REASON_LOGIN_EXPIRED",
            "REASON_NAMESPACES_FAILED",
            "REASON_NOT_ANSWERING",
            "REASON_NOT_RUNNING",
            "REASON_NO_CONTEXT",
            "REASON_PORT_TAKEN",
            "REASON_READINESS_FAILED",
            "REASON_READINESS_FORBIDDEN",
            "REASON_SIGNALLED",
            "REASON_STOPPED",
            "REASON_UNREACHABLE",
            "REASON_UNSTARTABLE",
        ]
    )
    assert forward.SLICE_SELECTOR == "--selector=kubernetes.io/service-name={name}"


def test_namespace_argvs_are_exact():
    """Fails if a namespace-wide read gains a selector, all-namespaces or pagination, or loses
    its explicit context or namespace."""
    head = [
        forward.KUBECTL,
        f"--context={CONTEXT}",
        f"--namespace={NAMESPACE}",
        f"--request-timeout={forward.LIST_TIMEOUT}",
        "get",
    ]
    assert namespace_services_argv(CONTEXT, NAMESPACE) == [*head, "service", "--output=json"]
    assert namespace_slices_argv(CONTEXT, NAMESPACE) == [*head, "endpointslices", "--output=json"]


def test_up_wires_the_namespace_reader():
    """Fails if portdeck up passes anything but the namespace-wide reader to the route."""
    from portdeck import cli

    assert cli.namespace_readiness is namespace_readiness
    assert not hasattr(cli, "service_readiness")
