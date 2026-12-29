"""Registered marks in the namespace listing, in-process only; kubectl is reached only
through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import run_page
from starlette.testclient import TestClient

from portdeck.proxy import DISCOVERY_PATH, LISTING_REGISTERED, LISTING_SCRIPT, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXT = "invented-ctx-east"
NAMESPACE = "demo"
NAMES = ("demo-orders", "sample-billing")
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=(CONTEXT,))
ROWS = '$$("#portdeck-listing-rows tr").map((r) => r.cells.map((c) => c.textContent))'


def _registered(**changes) -> Service:
    fields = {
        "name": "demo-orders",
        "context": CONTEXT,
        "namespace": NAMESPACE,
        "target": "svc/demo-orders",
        "remote_port": 8080,
        "local_port": 18080,
        "openapi_path": "/openapi.json",
        "environment": "dev",
        "read_only": True,
    }
    return Service(**{**fields, **changes})


def _ready(context: str, namespace: str, names: tuple[str, ...]) -> tuple[str, ...]:
    return ("ready",) * len(names)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _list(service: Service, read_readiness=_ready) -> list:
    app = build_app(
        (service,), ON, list_services=lambda c, n: NAMES, read_readiness=read_readiness
    )
    client = _client(app)
    response = client.get(
        DISCOVERY_PATH,
        params={"context": CONTEXT, "namespace": NAMESPACE},
        headers={"x-portdeck-token": _token(client)},
    )
    assert response.status_code == 200
    return response.json()


def _entries(*flags: bool) -> list[dict]:
    return [
        {"name": name, "readiness": "ready", "reason": None, "registered": flag}
        for name, flag in zip(NAMES, flags, strict=True)
    ]


def test_only_the_registered_entry_is_flagged(kubectl):
    """Fails if the registered entry is not flagged, or another entry is."""
    assert _list(_registered()) == _entries(True, False)
    assert kubectl.calls == []


def test_a_same_name_in_another_namespace_is_not_flagged(kubectl):
    """Fails if the match ignores the namespace."""
    assert _list(_registered(namespace="other")) == _entries(False, False)
    assert kubectl.calls == []


def test_a_same_name_in_another_context_is_not_flagged(kubectl):
    """Fails if the match ignores the context."""
    assert _list(_registered(context="invented-ctx-west")) == _entries(False, False)
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("target", "flagged"),
    [
        ("service/demo-orders", True),
        ("services/demo-orders", True),
        ("deployment/demo-orders", False),
        ("svc/demo-orders-v2", False),
        ("demo-orders", False),
    ],
)
def test_service_kinds_match_and_other_kinds_do_not(kubectl, target, flagged):
    """Fails if a service target is missed, or another kind or name is flagged."""
    assert _list(_registered(target=target)) == _entries(flagged, False)
    assert kubectl.calls == []


def test_the_names_only_answer_is_unchanged(kubectl):
    """Fails if the answer without a readiness reader gains the flag."""
    assert _list(_registered(), read_readiness=None) == list(NAMES)
    assert kubectl.calls == []


def test_the_page_shows_the_mark_only_on_registered_rows(kubectl):
    """Fails if the page marks an unregistered row or leaves a registered one unmarked."""
    app = build_app((), ON, list_services=lambda c, n: ())
    listed = DISCOVERY_PATH + "?context=invented-ctx-east&namespace=demo"
    steps = (
        '$("#portdeck-listing-context").value = "invented-ctx-east";\n'
        '$("#portdeck-listing-namespace").value = "demo";\n'
        'await click($("#portdeck-listing-run"));\n'
        "emit(" + ROWS + ");\n"
    )
    out = run_page(app, {"GET " + listed: [[200, _entries(True, False)]]}, steps)
    assert out["result"] == [
        ["demo-orders", "ready", LISTING_REGISTERED],
        ["sample-billing", "ready", ""],
    ]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_mark_is_written_through_text_content(kubectl):
    """Fails if the script loses the mark or writes markup."""
    assert json.dumps(LISTING_REGISTERED) in LISTING_SCRIPT
    assert "innerHTML" not in LISTING_SCRIPT
    assert kubectl.calls == []


def test_the_design_describes_the_registered_mark(kubectl):
    """Fails if docs/DESIGN.md does not describe the flag and the mark."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert '"readiness", "reason", "registered"}' in flat
    assert "an empty cell otherwise" in flat
    assert kubectl.calls == []
