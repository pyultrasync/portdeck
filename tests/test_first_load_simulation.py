"""The first-load timing model for three tabs on one origin; inferred, not measured."""

import heapq
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from portdeck.forward import LIST_TIMEOUT, list_service_names, namespace_readiness
from portdeck.ports import ANSWER_TIMEOUT
from portdeck.proxy import (
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    PAGE,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

# The assumed HTTP/1.1 per-host connection limit, shared by all tabs of one origin.
BROWSER_PER_HOST = 6
TARGET_SECONDS = 70
SERVICES_PER_TAB = 3
LIST_SECONDS = int(LIST_TIMEOUT.removesuffix("s"))
# kubectl runs of one /discovery listing on the success path: one service listing, then the
# namespace-wide service read and endpointslice read; held to the conftest fake's calls below.
LISTING_READS = 3


def simulate(requests_per_tab, tabs, serial_kubectl=False) -> float:
    """When the last request ends. All tabs open at t=0. A request is (seconds_held,
    kubectl_reads) or (seconds_held, kubectl_reads, not_before): it may start no earlier than
    not_before (default 0) and waits for one of BROWSER_PER_HOST connections, held until it ends.
    Its kubectl reads each take LIST_SECONDS: one after another inside the request, or, with
    serial_kubectl, one at a time across the whole server. Order is tab index, then request index.
    """
    queue = []
    for tab in range(tabs):
        for index, request in enumerate(requests_per_tab):
            held, reads, *rest = request
            queue.append(((rest[0] if rest else 0.0), tab, index, held, reads))
    queue.sort(key=lambda r: (r[0], r[1], r[2]))
    free_at = [0.0] * BROWSER_PER_HOST
    heapq.heapify(free_at)
    kubectl_free = 0.0
    last = 0.0
    for not_before, _tab, _index, held, reads in queue:
        start = max(not_before, heapq.heappop(free_at))
        end = start + held
        if serial_kubectl:
            for _ in range(reads):
                end = max(end, kubectl_free) + LIST_SECONDS
                kubectl_free = end
        else:
            end += reads * LIST_SECONDS
        heapq.heappush(free_at, end)
        last = max(last, end)
    return last


_LISTING = [(0.0, LISTING_READS)]
_REFUSED_LOADS = [
    (0.0, 0, attempt * LOAD_EVERY_MS / 1000)
    for _service in range(SERVICES_PER_TAB)
    for attempt in range(LOAD_ATTEMPTS)
]
_ADDRESS_LOADS = [(ANSWER_TIMEOUT, 0, 0.0)] + [
    (ANSWER_TIMEOUT, 0, ANSWER_TIMEOUT) for _service in range(SERVICES_PER_TAB)
]

SCENARIOS = {
    "S1": ("listing restored from the hash, kubectl reads parallel across tabs", _LISTING, False),
    "S2": ("listing restored from the hash, kubectl reads one at a time", _LISTING, True),
    "S3": ("document loads retried against a refusing upstream", _REFUSED_LOADS, False),
    "S4": ("address services: root check, then one admit re-check per /spec", _ADDRESS_LOADS, False),
}


def figures() -> dict[str, tuple[float, float]]:
    return {
        key: (simulate(reqs, tabs=1, serial_kubectl=serial),
              simulate(reqs, tabs=3, serial_kubectl=serial))
        for key, (_text, reqs, serial) in SCENARIOS.items()
    }


def most_likely() -> tuple[str, str]:
    """Scenarios that grow with tabs first, each group by distance to TARGET_SECONDS, ties to the
    earlier key; the cause is first and the runner-up second."""
    found = figures()
    keys = list(found)

    def rank(key: str) -> tuple[float, int]:
        return (abs(found[key][1] - TARGET_SECONDS), keys.index(key))

    growing = sorted((k for k in keys if found[k][1] > found[k][0]), key=rank)
    rest = sorted((k for k in keys if k not in growing), key=rank)
    ranked = growing + rest if growing else rest
    return ranked[0], ranked[1]


def test_listing_reads_carry_the_request_timeout(kubectl):
    """Fails if a /discovery listing runs a different number of kubectl reads or drops the limit."""
    service = (
        '{"kind": "Service", "metadata": {"name": "demo-orders"}, '
        '"spec": {"clusterIP": "10.0.0.1"}}'
    )
    slices = (
        '{"items": [{"metadata": {"labels": {"kubernetes.io/service-name": "demo-orders"}}, '
        '"endpoints": [{"conditions": {"ready": true}}]}]}'
    )
    kubectl.respond("services", (["service/demo-orders"], 0))
    kubectl.respond("service", ([f'{{"items": [{service}]}}'], 0))
    kubectl.respond("endpointslices", ([slices], 0))
    names = list_service_names("invented-ctx-east", "demo")
    assert names == ("demo-orders",)
    assert namespace_readiness("invented-ctx-east", "demo", names) == ("ready",)
    assert len(kubectl.calls) == LISTING_READS
    assert all(f"--request-timeout={LIST_TIMEOUT}" in argv for argv in kubectl.calls)


def test_refused_upstream_spec_is_retried():
    """Fails if a refused upstream on /spec stops being the 502 the page retries."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    service = Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )
    settings = Settings(port=9123, registry_path=Path("/nonexistent"))
    app = build_app((service,), settings, transport=httpx.MockTransport(refuse))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": token})
    assert response.status_code == 502


def test_page_retries_only_502():
    assert "response.status !== 502" in PAGE
    assert "attempt <= LOAD_ATTEMPTS" in PAGE


