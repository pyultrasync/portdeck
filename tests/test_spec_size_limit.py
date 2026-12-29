"""The document route refuses a fetched or local document larger than SPEC_MAX_BYTES."""

import dataclasses
import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import build_app
from portdeck.registry import Service
from portdeck.settings import Settings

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
BODY = json.dumps({"openapi": "3.1.0", "paths": {}}).encode()
FINAL_REFUSAL = "      if (response.status !== 502) {\n        showReason(c, reason);\n        return null;\n"
ROOT = Path(__file__).resolve().parents[1]


def _setup(handler=None, services=(SERVICE,)):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app(services, SETTINGS, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _serve(body: bytes):
    return lambda request: httpx.Response(200, content=body)


def _fetch(handler):
    client, calls = _setup(handler=handler)
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    return response, calls


def _local(tmp_path: Path, body: bytes):
    (tmp_path / "spec.json").write_bytes(body)
    service = dataclasses.replace(SERVICE, openapi_path=None, openapi_file=tmp_path / "spec.json")
    client, calls = _setup(handler=_serve(b""), services=(service,))
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    return response, calls


def test_the_limit_is_one_named_constant_of_10_mib():
    """Fails if the document size limit is not one named constant of 10 MiB."""
    assert proxy.SPEC_MAX_BYTES == 10 * 1024 * 1024


def test_a_fetched_document_at_the_limit_loads(monkeypatch):
    """Fails if a fetched document exactly at the limit is refused."""
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", len(BODY))
    response, _ = _fetch(_serve(BODY))
    assert response.status_code == 200
    assert json.loads(response.content) == (
        {**json.loads(BODY), "info": {"description": proxy.VIEWER_NOTE}}
    )


def test_a_fetched_document_over_the_limit_is_refused(monkeypatch):
    """Fails if a fetched document one byte over the limit is not refused with one line."""
    limit = len(BODY)
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", limit)
    response, calls = _fetch(_serve(BODY + b" "))
    assert response.status_code == 413
    assert response.text == (
        f"spec unavailable for demo-orders: the response is larger than {limit} bytes"
    )
    assert "\n" not in response.text
    assert len(calls) == 1


def test_a_local_document_at_the_limit_loads(monkeypatch, tmp_path):
    """Fails if a local document exactly at the limit is refused or fetched."""
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", len(BODY))
    response, calls = _local(tmp_path, BODY)
    assert response.status_code == 200
    assert json.loads(response.content) == (
        {**json.loads(BODY), "info": {"description": proxy.VIEWER_NOTE}}
    )
    assert calls == []


def test_a_local_document_over_the_limit_is_refused(monkeypatch, tmp_path):
    """Fails if a local document one byte over the limit is not refused with one line."""
    limit = len(BODY)
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", limit)
    response, calls = _local(tmp_path, BODY + b" ")
    assert response.status_code == 413
    assert response.text == (
        f"spec unavailable for demo-orders: the local document is larger than {limit} bytes"
    )
    assert calls == []


@pytest.mark.parametrize("headers", [{}, {"content-length": "1"}])
def test_an_oversized_fetch_reads_at_most_limit_plus_one_bytes(monkeypatch, headers):
    """Fails if an oversized fetch reads past limit+1 bytes or trusts Content-Length."""
    limit = 16
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", limit)

    class Trickle(httpx.AsyncByteStream):
        def __init__(self):
            self.pulled = 0

        async def __aiter__(self):
            for _ in range(64):
                if self.pulled + 1 > limit + 1:
                    raise AssertionError("read past limit+1 bytes")
                self.pulled += 1
                yield b"x"

    fake = Trickle()
    response, _ = _fetch(lambda request: httpx.Response(200, headers=headers, stream=fake))
    assert response.status_code == 413
    assert fake.pulled == limit + 1


def test_the_size_refusal_is_final_for_the_page(monkeypatch):
    """Fails if the size refusal is a status the page would retry."""
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", len(BODY))
    client, _ = _setup(handler=_serve(BODY + b" "))
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    assert response.status_code != 502
    assert FINAL_REFUSAL in client.get("/").text


def test_the_docs_state_the_limit():
    """Fails if DESIGN.md or SETUP.md stop stating the document size limit."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    setup = " ".join((ROOT / "docs" / "SETUP.md").read_text().split())
    assert "`SPEC_MAX_BYTES` (10 MiB, 10485760 bytes), fetched or local" in design
    assert "larger than 10 MiB (10485760 bytes)" in setup
    assert "`openapiFile`, is refused" in setup
    assert str(proxy.SPEC_MAX_BYTES) in design
    assert str(proxy.SPEC_MAX_BYTES) in setup
