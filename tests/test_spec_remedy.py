"""The nothing-answering spec refusal names the remedy that fits how the page is served."""

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import httpx
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import SPEC_REMEDY_SERVE, SPEC_REMEDY_UP, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
SERVICE = Service(
    name="demo-orders",
    context="demo-cluster",
    namespace="demo",
    target="svc/demo-orders",
    remote_port=8080,
    local_port=18080,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
)
NOTHING = "spec unavailable for demo-orders: nothing answering on 127.0.0.1:18080; "


def _refuse_connect(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def _spec(settings: Settings, up: bool) -> httpx.Response:
    live = {"demo-orders": SimpleNamespace(state="running", reason="forward running")}
    app = build_app(
        (SERVICE,),
        settings,
        transport=httpx.MockTransport(_refuse_connect),
        live=(lambda: live) if up else None,
        page_forward=(lambda s: None, lambda s: None) if up else None,
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client.get("/spec/demo-orders", headers={"x-portdeck-token": token})


def test_serve_remedy_is_unchanged():
    """Fails if the line under serve differs from the forward command question."""
    response = _spec(SETTINGS, up=False)
    assert response.status_code == 502
    assert response.text == NOTHING + "is portdeck forward running?"


def test_up_remedy_names_forward_state_and_start():
    """Fails if the line under up with the start control does not name the state and start."""
    response = _spec(SETTINGS, up=True)
    assert response.status_code == 502
    assert response.text == (
        NOTHING + "see the row's forward state; press start if it shows not forwarding"
    )
    assert "portdeck forward" not in response.text
    assert "\n" not in response.text


def test_up_with_start_control_off_keeps_serve_remedy():
    """Fails if up without the start control names a control the page does not show."""
    response = _spec(dataclasses.replace(SETTINGS, page_forward=False), up=True)
    assert response.status_code == 502
    assert response.text == NOTHING + SPEC_REMEDY_SERVE


def test_up_remedy_uses_page_words():
    """Fails if the up remedy drifts from the page's forward word or start button."""
    assert proxy.FORWARD_MARK_OFF in SPEC_REMEDY_UP
    assert "press start" in SPEC_REMEDY_UP


def test_remedy_does_not_change_retry():
    """Fails if either remedy changes the retried status or the retry bounds."""
    assert proxy.LOAD_EVERY_MS == 1000
    assert proxy.LOAD_ATTEMPTS == 20
    assert _spec(SETTINGS, up=True).status_code == 502
    assert _spec(SETTINGS, up=False).status_code == 502


def test_design_states_both_remedies():
    """Fails if DESIGN.md stops stating both remedies in the spec refusal section."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    after = design.split("\n### Spec refusals: final and retried\n", 1)[1]
    section = " ".join(after.split("\n#", 1)[0].split())
    for marker in (
        "Every reason line is unchanged",
        "`; is portdeck forward running?` (`SPEC_REMEDY_SERVE`)",
        ("`; see the row's forward state; press start if it shows not forwarding` "
         "(`SPEC_REMEDY_UP`)"),
    ):
        assert marker in section, marker
