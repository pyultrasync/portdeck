"""An unfollowed 3xx except 304 on the document path is a final refusal; the relay passes
redirects through."""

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
DEST = "http://elsewhere.invalid/landing-7f3q"


def _client(answer):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return answer()

    app = build_app((SERVICE,), SETTINGS, transport=httpx.MockTransport(record))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, token, page, calls


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_off_the_origin_is_a_final_refusal_naming_its_target(status):
    """Fails if an off-origin redirect is not the final refusal or its line omits its target."""
    client, token, _, calls = _client(
        lambda: httpx.Response(status, headers={"Location": DEST}, content=b"moved")
    )
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": token})
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.text == (
        f"spec unavailable for demo-orders: upstream answered {status}; "
        f"the redirect to {DEST} is not followed: it leaves http://127.0.0.1:18080"
    )
    assert "\n" not in response.text
    assert "location" not in response.headers
    assert len(calls) == 1


def test_a_304_keeps_todays_retried_answer():
    """Fails if a 304 stops being a retried 502 with its unchanged line."""
    client, token, _, calls = _client(lambda: httpx.Response(304, headers={"Location": DEST}))
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": token})
    assert response.status_code == 502
    assert response.text == "spec unavailable for demo-orders: upstream answered 304"
    assert len(calls) == 1


def test_the_page_shows_a_non_502_once():
    """Fails if the page stops showing a non-502 answer once without retrying it."""
    _, _, page, _ = _client(lambda: httpx.Response(200))
    assert (
        "      if (response.status !== 502) {\n"
        "        showReason(c, reason);\n"
        "        return null;\n"
    ) in page


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_proxied_redirect_is_relayed_unchanged_and_unfollowed(status):
    """Fails if the relay follows a redirect or changes its status, location, headers or body."""
    client, token, _, calls = _client(
        lambda: httpx.Response(
            status, headers={"Location": DEST, "x-demo-mark": "kept"}, content=b"moved-body"
        )
    )
    response = client.get(
        "/proxy/demo-orders/orders",
        headers={
            proxy.TOKEN_HEADER: token,
            proxy.REQUEST_HEADER: "1",
            "sec-fetch-site": "same-origin",
        },
        follow_redirects=False,
    )
    assert response.status_code == status
    assert response.headers["location"] == DEST
    assert response.headers["x-demo-mark"] == "kept"
    assert response.content == b"moved-body"
    assert len(calls) == 1
    assert calls[0].url == httpx.URL("http://127.0.0.1:18080/orders")


def test_the_redirect_statuses_kept_retried_are_one_named_constant():
    """Fails if the redirect statuses kept retried are not one named constant of 304."""
    assert proxy.SPEC_REDIRECT_RETRIED == frozenset({304})


def test_the_design_names_redirects_final_and_304_retried():
    """Fails if DESIGN.md stops naming unfollowed redirects final and 304 retried."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("\n### Spec refusals: final and retried\n", 1)[1].split("\n#", 1)[0]
    section = " ".join(section.split())
    assert "any 3xx except 304 (`SPEC_REDIRECT_RETRIED`) that the fetch does not follow" in section
    assert "304, 408 and 429 and a server error included" in section
