"""An API document written as YAML is read like its JSON twin, or refused in one line.

No socket is opened and no name is resolved: the app runs under TestClient and every upstream
call reaches an httpx.MockTransport. Every name and host here is invented.
"""

import asyncio
import dataclasses
import json
import tomllib
from pathlib import Path

import httpx
import pytest
import yaml
from starlette.testclient import TestClient

from portdeck import document, proxy
from portdeck.proxy import PROBE_PATHS, SPEC_FINAL_STATUS, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=True,
)
SERVICE = Service(
    name="demo-orders",
    context="demo-cluster",
    namespace="demo",
    target="svc/demo-orders",
    remote_port=8080,
    local_port=18080,
    openapi_path="/openapi.yaml",
    environment="dev",
    read_only=False,
)
SAMPLE = {
    "openapi": "3.1.0",
    "info": {"title": "Invented Orders", "version": "2.1", "description": "Two\nlines\n"},
    "paths": {
        "/orders/{id}": {
            "get": {
                "deprecated": False,
                "parameters": [{"name": "id", "in": "path", "required": True}],
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}
YAML = b"""\
# An invented document
openapi: 3.1.0
info:
  title: Invented Orders
  version: "2.1"
  description: |
    Two
    lines
paths:
  /orders/{id}:
    get:
      deprecated: false
      parameters:
        - name: id
          in: path
          required: true
      responses:
        200:
          description: ok
"""
LINE = "spec unavailable for demo-orders: the response "
NO_VERSION = (
    "spec unavailable for demo-orders: the document declares no openapi or swagger version"
)
HTML = b"<!doctype html>\n<html><body>Invented page</body></html>\n"
SMALL_LIMIT = 2000
LIST_BOMB = b"openapi: 3.1.0\nl0: &l0 [x, x]\n" + b"".join(
    b"l%d: &l%d [*l%d, *l%d]\n" % (n, n, n - 1, n - 1) for n in range(1, 41)
)
MERGE_BOMB = b"openapi: 3.1.0\nm0: &m0 {k: v}\n" + b"".join(
    b"m%d: &m%d {<<: [*m%d, *m%d]}\n" % (n, n, n - 1, n - 1) for n in range(1, 41)
)


def _setup(handler, services=(SERVICE,)):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app(services, SETTINGS, transport=httpx.MockTransport(record), spec_probe=True)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _serve(body: bytes, media: str = "application/yaml", path: str | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if path is not None and request.url.path != path:
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": media})

    return handler


def _get_spec(body: bytes, media: str = "application/yaml") -> httpx.Response:
    client, calls = _setup(_serve(body, media))
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    assert [call.url.path for call in calls] == ["/openapi.yaml"]
    return response


def _local(tmp_path: Path, body: bytes):
    (tmp_path / "spec.yaml").write_bytes(body)
    service = dataclasses.replace(SERVICE, openapi_path=None, openapi_file=tmp_path / "spec.yaml")
    client, calls = _setup(_serve(b""), services=(service,))
    response = client.get("/spec/demo-orders", headers={"x-portdeck-token": _token(client)})
    return response, calls


def _probe(handler):
    client, calls = _setup(handler)
    response = client.post(
        "/probe/demo-orders",
        headers={"x-portdeck-token": _token(client), "x-portdeck-request": "1"},
    )
    assert response.status_code == 200
    return response.json(), calls


def _refused(body: bytes, status: int, text: str) -> None:
    response = _get_spec(body)
    assert response.status_code == status
    assert response.text == text
    assert "\n" not in response.text
    assert "Traceback" not in response.text


def _read(body: bytes) -> object:
    return document.read_document(body, proxy.SPEC_MAX_BYTES)


@pytest.mark.parametrize(
    "media", ["application/yaml", "text/yaml", "application/x-yaml", "text/plain"]
)
def test_a_yaml_document_is_answered_as_its_json_twin(media):
    """Fails if a fetched YAML document is refused or differs from the same document as JSON."""
    response = _get_spec(YAML, media)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.content == _get_spec(json.dumps(SAMPLE).encode()).content


def test_a_local_yaml_document_is_answered_without_a_call(tmp_path):
    """Fails if a local YAML document differs from the fetched one or is asked for upstream."""
    response, calls = _local(tmp_path, YAML)
    assert response.status_code == 200
    assert response.content == _get_spec(json.dumps(SAMPLE).encode()).content
    assert calls == []


def test_the_probe_finds_a_yaml_document_at_the_same_paths():
    """Fails if the probe misses a YAML document or asks any path but today's twelve."""
    assert PROBE_PATHS == (
        "/openapi.json",
        "/docs/openapi.json",
        "/api/openapi.json",
        "/v3/api-docs",
        "/v2/api-docs",
        "/swagger.json",
        "/swagger/v1/swagger.json",
        "/api-docs",
        "/api-json",
        "/docs-json",
        "/openapi/v1.json",
        "/swagger/doc.json",
    )
    outcome, calls = _probe(_serve(YAML, path=PROBE_PATHS[3]))
    assert outcome["state"] == "found"
    assert outcome["path"] == PROBE_PATHS[3]
    assert outcome["title"] == "Invented Orders"
    assert outcome["version"] == "2.1"
    assert sorted(call.url.path for call in calls) == sorted(PROBE_PATHS)


def test_the_address_check_finds_a_yaml_document():
    """Fails if the typed address check does not read a YAML document."""
    transport = httpx.MockTransport(_serve(YAML, path=PROBE_PATHS[0]))
    [result] = asyncio.run(
        proxy.check_addresses(["http://orders.invented.test:8443/"], (), 9123, transport)
    )
    assert result["state"] == "found"
    assert result["path"] == PROBE_PATHS[0]
    assert result["title"] == "Invented Orders"
    assert result["version"] == "2.1"


@pytest.mark.parametrize(
    "body",
    [
        b"openapi: a: b",
        b"openapi: 3.1.0\n---\nopenapi: 3.1.0\n",
        b"- " * 100000,
        b'a: "\\UFFFFFFFF"',
    ],
    ids=["malformed", "two-documents", "deep-nesting", "bad-escape"],
)
def test_unreadable_yaml_is_refused_in_one_line(body):
    """Fails if unreadable YAML is not refused with the one fixed line."""
    _refused(
        body,
        SPEC_FINAL_STATUS,
        "spec unavailable for demo-orders: the response is not a JSON or YAML document",
    )


def test_json_cut_short_keeps_its_own_line():
    """Fails if evident JSON cut short is no longer refused as not a JSON document."""
    _refused(b'{"openapi": ', SPEC_FINAL_STATUS, LINE + "is not a JSON document")


def test_yaml_over_the_limit_is_refused_before_it_is_read(monkeypatch):
    """Fails if YAML one byte over the limit is parsed or not refused with the size line."""

    def never(content, limit):
        raise AssertionError("an oversized document was parsed")

    limit = len(YAML) - 1
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", limit)
    monkeypatch.setattr(proxy, "read_document", never)
    _refused(YAML, 413, LINE + f"is larger than {limit} bytes")


@pytest.mark.parametrize(
    "value",
    ["!!python/name:os.system ''", "!invented text", "!!set {a: null}"],
    ids=["python-name", "invented", "set"],
)
def test_a_tag_json_cannot_carry_is_refused(value):
    """Fails if a tag outside the standard scalars, lists and maps is not refused."""
    _refused(
        f"openapi: 3.1.0\nx-invented: {value}\n".encode(),
        SPEC_FINAL_STATUS,
        LINE + document.NOT_PLAIN,
    )


def test_a_tag_that_names_a_command_never_runs_it(tmp_path):
    """Fails if a tag naming a command is not refused or its command runs."""
    marker = tmp_path / "marker"
    value = f"!!python/object/apply:os.system ['touch {marker}']"
    _refused(
        f"openapi: 3.1.0\nx-invented: {value}\n".encode(),
        SPEC_FINAL_STATUS,
        LINE + document.NOT_PLAIN,
    )
    assert not marker.exists()


@pytest.mark.parametrize("body", [b"a: &a [*a]", b"a: &a\n  <<: *a\n"], ids=["list", "merge"])
def test_an_alias_that_refers_to_itself_is_refused(body):
    """Fails if a recursive alias is followed or not refused with its own line."""
    _refused(body, SPEC_FINAL_STATUS, LINE + document.REFERS_TO_ITSELF)


@pytest.mark.parametrize("body", [LIST_BOMB, MERGE_BOMB], ids=["list", "merge"])
def test_aliases_that_expand_past_the_limit_are_refused(monkeypatch, body):
    """Fails if a small document whose aliases expand past the limit is not refused."""
    assert len(body) < SMALL_LIMIT
    monkeypatch.setattr(proxy, "SPEC_MAX_BYTES", SMALL_LIMIT)
    _refused(body, 413, LINE + document.TOO_LARGE_EXPANDED.format(limit=SMALL_LIMIT))


def test_keys_and_dates_arrive_as_text():
    """Fails if an unquoted status code, date key or date value is not a JSON string."""
    response = _get_spec(
        b"openapi: 3.1.0\nx-invented:\n  200: ok\n  2026-01-02: day\n  since: 2026-01-02\n"
    )
    assert response.status_code == 200
    assert response.json()["x-invented"] == {
        "200": "ok",
        "2026-01-02": "day",
        "since": "2026-01-02",
    }


HEX = "0x" + "F" * 9000


@pytest.mark.parametrize(
    ("text", "expected"),
    [(word, word) for word in ("on", "yes", "no", "off", ".nan", ".inf", "12:30")]
    + [("true", True), ("null", None), ("0x1F", 31), ("1.5", 1.5)]
    + [pytest.param(HEX, HEX, id="long-hex")],
)
def test_a_plain_value_is_what_json_can_carry(text, expected):
    """Fails if a plain YAML value becomes anything but its JSON value or its own text."""
    response = _get_spec(f"openapi: 3.1.0\nx-invented: {text}\n".encode())
    assert response.status_code == 200
    value = response.json()["x-invented"]
    assert value == expected
    assert type(value) is type(expected)


def test_a_merge_key_fills_only_missing_keys():
    """Fails if a merge key is not expanded or overrides a key set in the mapping itself."""
    data = _read(b"base: &base {a: 1, b: 2}\nuse:\n  b: 3\n  <<: *base\n")
    assert data == {"base": {"a": 1, "b": 2}, "use": {"a": 1, "b": 3}}


@pytest.mark.parametrize(
    ("body", "text"),
    [
        (HTML, LINE + "is not a JSON document"),
        (b"Invented plain text\n", LINE + "is not a JSON document"),
        (b"title: Invented Orders\npaths: {}\n", NO_VERSION),
    ],
    ids=["html", "plain-text", "no-version"],
)
def test_text_that_is_no_api_document_is_refused(body, text):
    """Fails if HTML, plain text or YAML without a version passes as an API document."""
    _refused(body, SPEC_FINAL_STATUS, text)
    outcome, _ = _probe(_serve(body, "text/plain"))
    assert outcome["state"] == "no-document"


def test_the_pure_python_loader_reads_the_same(monkeypatch):
    """Fails if a machine without the C loader reads the sample differently."""
    assert _read(YAML) == SAMPLE
    monkeypatch.setattr(document, "YAML_LOADER", yaml.SafeLoader)
    assert _read(YAML) == SAMPLE


def test_pyyaml_is_declared_and_locked():
    """Fails if pyyaml is missing from the declared or the locked dependencies."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert any(entry.lower().startswith("pyyaml") for entry in project["dependencies"])
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    [portdeck] = [package for package in lock["package"] if package["name"] == "portdeck"]
    assert "pyyaml" in [entry["name"] for entry in portdeck["dependencies"]]
