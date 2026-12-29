"""Spec refusals that waiting cannot fix are final for the page; the rest stay retried."""

import dataclasses
import errno
import json
import os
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
BODY = json.dumps({"openapi": "3.1.0", "paths": {}}).encode()
DECISION_PREFIX = "      if (response.status !== "
DECISION_SUFFIX = ") {"
FINAL_BRANCH = "        showReason(c, reason);\n        return null;\n"
P = "spec unavailable for demo-orders: "


def _serve(status: int, body: bytes):
    return lambda request: httpx.Response(status, content=body)


def _refuse_connect(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


FETCHED = {
    "not-json": (_serve(200, b"not json"), P + "the response is not a JSON document"),
    "no-version": (
        _serve(200, b'{"paths": {}}'),
        P + "the document declares no openapi or swagger version",
    ),
    "upstream-not-found": (_serve(404, b"missing"), P + "upstream answered 404"),
    "connect-error": (
        _refuse_connect,
        P + "nothing answering on 127.0.0.1:18080; is portdeck forward running?",
    ),
    "server-error": (_serve(500, b"boom"), P + "upstream answered 500"),
}
FINAL = ("not-json", "no-version", "upstream-not-found", "local-missing", "local-unreadable")
RETRIED = ("connect-error", "server-error")


def _setup(handler, services=(SERVICE,)):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app(services, SETTINGS, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _get_spec(handler, services=(SERVICE,)):
    client, calls = _setup(handler, services)
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    return response, calls


def _answer(case: str, tmp_path: Path):
    if case in FETCHED:
        handler, expected = FETCHED[case]
        response, calls = _get_spec(handler)
        return response, calls, expected
    if case == "local-missing":
        file = tmp_path / "spec.json"
        expected = P + f"local document not found: {tmp_path / 'spec.json'}"
    else:
        file = tmp_path
        expected = P + f"cannot read local document {tmp_path}: {os.strerror(errno.EISDIR)}"
    service = dataclasses.replace(SERVICE, openapi_path=None, openapi_file=file)
    response, calls = _get_spec(_serve(200, BODY), services=(service,))
    return response, calls, expected


def _retried_status(page: str) -> int:
    body = page.split("async function loadDocument(c) {\n", 1)[1].split("\n}\n", 1)[0]
    lines = [line for line in body.splitlines() if line.startswith(DECISION_PREFIX)]
    assert len(lines) == 1 and lines[0].endswith(DECISION_SUFFIX)
    assert lines[0] + "\n" + FINAL_BRANCH in body
    return int(lines[0][len(DECISION_PREFIX) : -len(DECISION_SUFFIX)])


def test_the_final_status_is_one_named_constant():
    """Fails if the final refusal status is not one named constant of 422."""
    assert proxy.SPEC_FINAL_STATUS == 422


@pytest.mark.parametrize("case", FINAL)
def test_each_final_refusal_is_final_with_its_unchanged_line(case, tmp_path):
    """Fails if a final refusal is not the final status with its unchanged one-line reason."""
    response, calls, expected = _answer(case, tmp_path)
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.status_code != 502
    assert response.text == expected
    assert "\n" not in response.text
    assert len(calls) == (1 if case in FETCHED else 0)


@pytest.mark.parametrize("case", RETRIED)
def test_each_retried_refusal_keeps_502_and_its_line(case, tmp_path):
    """Fails if a retried refusal stops being 502 or its reason line drifts."""
    response, calls, expected = _answer(case, tmp_path)
    assert response.status_code == 502
    assert response.text == expected
    assert len(calls) == 1


def test_the_page_retries_no_final_refusal_and_both_retried_cases(monkeypatch, tmp_path):
    """Fails if the page would retry a final refusal or stop retrying a retried one."""
    client, _ = _setup(_serve(200, BODY))
    retried = _retried_status(client.get("/").text)
    for case in FINAL:
        own = tmp_path / case
        own.mkdir()
        response, _, _ = _answer(case, own)
        assert response.status_code != retried, case
    for case in RETRIED:
        response, _, _ = _answer(case, tmp_path)
        assert response.status_code == retried, case
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", len(BODY))
    response, _ = _get_spec(_serve(200, BODY + b" "))
    assert response.status_code == 413
    assert 413 != retried


def test_the_design_lists_final_and_retried_refusals():
    """Fails if DESIGN.md stops naming every final and retried spec refusal."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    heading = "\n### Spec refusals: final and retried\n"
    assert design.count(heading) == 1
    section = " ".join(design.split(heading, 1)[1].split("\n#", 1)[0].split())
    for marker in (
        "`SPEC_FINAL_STATUS` (422)",
        "not a JSON document",
        "declares no openapi or swagger version",
        "local document not found",
        "cannot read local document",
        "upstream answered 404",
        "larger than `SPEC_MAX_BYTES`",
        "nothing answering on the local port",
        "a server error included",
        "retried every `LOAD_EVERY_MS` (1 s), at most `LOAD_ATTEMPTS` (20) times",
        "Every reason line is unchanged",
    ):
        assert marker in section, marker
