"""A non-404 4xx or a 3xx except 304 on the document path is final; 408, 429, 304, 5xx retried."""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import SPEC_FINAL_STATUS, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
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
P = "spec unavailable for demo-orders: "


def _get_spec(status: int):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, content=b"x")

    app = build_app((SERVICE,), SETTINGS, transport=httpx.MockTransport(record))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": token})
    return response, calls


def test_the_retried_client_statuses_are_one_named_constant():
    """Fails if the retried client statuses are not one named constant of 408 and 429."""
    assert proxy.SPEC_RETRIED_CLIENT == frozenset({408, 429})


@pytest.mark.parametrize("status", [401, 403, 400, 405, 410])
def test_a_client_error_is_final_naming_its_status(status):
    """Fails if a client error is not the final status with one line naming it."""
    response, calls = _get_spec(status)
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.text == P + f"upstream answered {status}"
    assert "\n" not in response.text
    assert len(calls) == 1


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_timeouts_rate_limits_and_server_errors_stay_retried(status):
    """Fails if a timeout, rate limit or server error stops being a retried 502."""
    response, calls = _get_spec(status)
    assert response.status_code == 502
    assert response.text == P + f"upstream answered {status}"
    assert len(calls) == 1


def test_a_redirect_with_no_location_is_final():
    """Fails if a 302 with no Location is not the final refusal with its line."""
    response, calls = _get_spec(302)
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.text == P + "upstream answered 302 with no redirect to follow"
    assert len(calls) == 1


def test_a_304_is_unchanged_and_retried():
    """Fails if a 304 is followed or stops being a retried 502 with its line."""
    response, calls = _get_spec(304)
    assert response.status_code == 502
    assert response.text == P + "upstream answered 304"
    assert len(calls) == 1


def test_404_is_still_final():
    """Fails if an upstream 404 stops being the final status with its line."""
    response, calls = _get_spec(404)
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.text == P + "upstream answered 404"
    assert len(calls) == 1


def test_the_design_names_the_final_client_errors():
    """Fails if DESIGN.md stops naming which client errors are final and which are retried."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("\n### Spec refusals: final and retried\n", 1)[1].split("\n#", 1)[0]
    section = " ".join(section.split())
    assert "any other 4xx except 408 and 429 (`SPEC_RETRIED_CLIENT`)" in section
    assert "408 and 429 and a server error included" in section
