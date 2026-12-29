"""The proxy's six checks (docs/DESIGN.md) and its read-only rule, held in-process.

No socket is opened: the app runs under TestClient and upstream calls reach a mock transport.
"""

import base64
import dataclasses
import hashlib
import json
import logging
import socket
import tomllib
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    EMPTY_CARD_ELEMENT,
    READ_ONLY_MARK,
    REQUEST_HEADER,
    SCALAR_INTEGRITY,
    SPEC_FINAL_STATUS,
    TOKEN_HEADER,
    VIEWER_FILE,
    VIEWER_NOTE,
    VIEWER_ROUTE,
    _page,
    build_app,
)
from portdeck.registry import Service, load_registry
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SERVICES = (
    Service(
        name="demo-orders",
        context="demo-cluster",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="demo-cluster",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
WRITE_METHODS = ["POST", "PUT", "PATCH", "DELETE"]
SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "demo-orders", "version": "1"},
    "paths": {"/orders/{id}": {"get": {"responses": {"200": {"description": "ok"}}}}},
}


def _setup(handler=None, settings: Settings = SETTINGS, services=SERVICES):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if handler is not None:
            return handler(request)
        return httpx.Response(
            200, headers={"x-up": "1", "access-control-allow-origin": "*"}, content=b"ok"
        )

    app = build_app(services, settings, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _valid(token: str, method: str = "GET") -> dict[str, str]:
    headers = {"x-portdeck-token": token}
    if method != "GET":
        headers["x-portdeck-request"] = "1"
    return headers


def test_build_app_opens_no_socket(monkeypatch):
    """Fails if build_app opens a socket instead of only building the app."""

    def refuse(*args, **kwargs):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket.socket, "__init__", refuse)
    build_app(SERVICES, SETTINGS)


def test_the_root_page_carries_the_token():
    """Fails if GET / stops serving an HTML page holding the token."""
    client, _ = _setup()
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert len(_token(client)) >= 32 and _token(client) in response.text


def test_a_valid_call_is_relayed_to_the_local_port():
    """Fails if a valid call stops reaching 127.0.0.1:localPort with its path and query."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/orders/7?expand=items", headers=_valid(token))
    assert response.status_code == 200
    assert response.content == b"ok"
    assert response.headers["x-up"] == "1"
    assert len(calls) == 1
    assert str(calls[0].url) == "http://127.0.0.1:18080/orders/7?expand=items"
    assert "x-portdeck-token" not in calls[0].headers


def test_check_1_a_non_loopback_client_is_refused():
    """Fails if a client not on 127.0.0.1 is relayed."""
    client, calls = _setup()
    token = _token(client)
    remote = TestClient(client.app, base_url="http://127.0.0.1:9123", client=("192.0.2.10", 50000))
    response = remote.get("/proxy/demo-orders/x", headers=_valid(token))
    assert response.status_code == 403
    assert calls == []


def test_check_2_a_foreign_host_header_is_refused():
    """Fails if a request with a Host other than 127.0.0.1:port (DNS rebinding) is relayed."""
    client, calls = _setup()
    headers = _valid(_token(client)) | {"host": "evil.example:9123"}
    response = client.get("/proxy/demo-orders/x", headers=headers)
    assert response.status_code == 403
    assert calls == []


@pytest.mark.parametrize("path", ["/", "/spec/demo-orders", "/proxy/demo-orders/x"])
def test_a_localhost_host_at_the_own_port_is_told_the_address(path):
    """Fails if Host localhost at the own port is not refused with the address to open."""
    client, calls = _setup()
    token = _token(client)
    response = client.get(path, headers=_valid(token) | {"host": "localhost:9123"})
    assert response.status_code == 403
    assert response.text == "refused: unexpected Host; open http://127.0.0.1:9123/"
    assert calls == []


@pytest.mark.parametrize("path", ["/", "/spec/demo-orders", "/proxy/demo-orders/x"])
@pytest.mark.parametrize(
    "host",
    [
        "evil.example:9123",
        "localhost:9124",
        "localhost",
        "LOCALHOST:9123",
        "127.0.0.2:9123",
        "[::1]:9123",
    ],
)
def test_every_other_unexpected_host_keeps_the_plain_refusal(path, host):
    """Fails if any other unexpected Host is told an address or gets a changed refusal."""
    client, calls = _setup()
    token = _token(client)
    response = client.get(path, headers=_valid(token) | {"host": host})
    assert response.status_code == 403
    assert response.text == "refused: unexpected Host"
    assert "127.0.0.1" not in response.text
    assert calls == []


def test_the_named_address_comes_from_settings_not_the_request():
    """Fails if the named address is not built from the configured port."""
    client, _ = _setup(settings=dataclasses.replace(SETTINGS, port=9200))
    response = client.get("/", headers={"host": "localhost:9200"})
    assert response.status_code == 403
    assert response.text == "refused: unexpected Host; open http://127.0.0.1:9200/"


def test_check_3_a_non_get_without_the_custom_header_is_refused():
    """Fails if a POST without x-portdeck-request: 1 is relayed."""
    client, calls = _setup()
    response = client.post("/proxy/demo-orders/x", headers={"x-portdeck-token": _token(client)})
    assert response.status_code == 403
    assert calls == []


def test_check_4_a_cross_site_request_is_refused():
    """Fails if a request with Sec-Fetch-Site other than same-origin is relayed."""
    client, calls = _setup()
    headers = _valid(_token(client)) | {"sec-fetch-site": "cross-site"}
    response = client.get("/proxy/demo-orders/x", headers=headers)
    assert response.status_code == 403
    assert calls == []


@pytest.mark.parametrize("token", [None, "wrong"])
def test_check_6_a_missing_or_wrong_token_is_refused(token):
    """Fails if a call without the page's token is relayed."""
    client, calls = _setup()
    _token(client)
    headers = {} if token is None else {"x-portdeck-token": token}
    response = client.get("/proxy/demo-orders/x", headers=headers)
    assert response.status_code == 403
    assert calls == []


def test_check_5_no_allow_origin_header_is_ever_sent():
    """Fails if any response carries Access-Control-Allow-Origin."""
    client, _ = _setup()
    token = _token(client)
    responses = [
        client.get("/"),
        client.get("/proxy/demo-orders/x", headers=_valid(token)),
        client.get("/proxy/demo-orders/x"),
    ]
    assert [r.status_code for r in responses] == [200, 200, 403]
    assert all("access-control-allow-origin" not in r.headers for r in responses)


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_a_read_only_service_relays_safe_methods(method):
    """Fails if a read-only service refuses GET, HEAD or OPTIONS."""
    client, calls = _setup()
    token = _token(client)
    response = client.request(method, "/proxy/sample-billing/x", headers=_valid(token, method))
    assert response.status_code == 200
    assert len(calls) == 1


@pytest.mark.parametrize("method", WRITE_METHODS)
def test_a_read_only_service_refuses_write_methods(method):
    """Fails if a read-only service relays a method other than GET, HEAD or OPTIONS."""
    client, calls = _setup()
    token = _token(client)
    response = client.request(method, "/proxy/sample-billing/x", headers=_valid(token, method))
    assert response.status_code == 405
    assert calls == []


def test_the_token_is_per_app_and_not_a_setting():
    """Fails if two apps share a token or Settings gains a token field."""
    first, _ = _setup()
    second, _ = _setup()
    assert _token(first) != _token(second)
    assert "token" not in {f.name for f in dataclasses.fields(Settings)}


def test_the_token_is_in_no_response_header():
    """Fails if the token appears in a header of the page, a relayed call or a refusal."""
    client, _ = _setup()
    token = _token(client)
    responses = [
        client.get("/"),
        client.get("/proxy/demo-orders/x", headers=_valid(token)),
        client.post("/proxy/demo-orders/x", headers={"x-portdeck-token": token}),
    ]
    assert [r.status_code for r in responses] == [200, 200, 403]
    assert all(token not in value for r in responses for value in r.headers.values())


def test_the_token_is_never_logged_or_printed(caplog, capsys):
    """Fails if the token reaches a log record or stdout/stderr."""
    caplog.set_level(logging.DEBUG)
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/x", headers=_valid(token))
    assert response.status_code == 200 and len(calls) == 1
    captured = capsys.readouterr()
    assert token not in caplog.text
    assert token not in captured.out and token not in captured.err


def test_an_unreachable_upstream_gives_502():
    """Fails if a connection error upstream is not turned into a 502."""

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client, calls = _setup(handler=fail)
    response = client.get("/proxy/demo-orders/x", headers=_valid(_token(client)))
    assert response.status_code == 502
    assert response.text == "upstream unreachable: demo-orders"
    assert len(calls) == 1


def test_an_unknown_service_gives_404():
    """Fails if a service not in the registry is relayed or not answered 404."""
    client, calls = _setup()
    response = client.get("/proxy/no-such-service/x", headers=_valid(_token(client)))
    assert response.status_code == 404
    assert calls == []


def _answer(status: int, body: bytes, headers=None):
    return lambda request: httpx.Response(status, headers=headers, content=body)


def _spec_error(handler, status: int = 502) -> tuple[str, list]:
    client, calls = _setup(handler=handler)
    response = client.get("/spec/demo-orders", headers=_valid(_token(client)))
    assert response.status_code == status
    assert "demo-orders" in response.text and "\n" not in response.text
    return response.text, calls


def test_the_spec_route_returns_the_document_from_the_local_port():
    """Fails if a valid spec fetch stops returning the JSON read from 127.0.0.1:localPort."""
    client, calls = _setup(handler=_answer(200, json.dumps(SPEC).encode()))
    response = client.get("/spec/demo-orders", headers=_valid(_token(client)))
    assert response.status_code == 200
    assert response.json() == {**SPEC, "info": {**SPEC["info"], "description": VIEWER_NOTE}}
    assert response.headers["content-type"].startswith("application/json")
    assert len(calls) == 1
    assert str(calls[0].url) == "http://127.0.0.1:18080/openapi.json"
    assert "x-portdeck-token" not in calls[0].headers


def test_the_spec_route_accepts_a_swagger_document():
    """Fails if a document declaring a swagger version is refused."""
    client, _ = _setup(handler=_answer(200, b'{"swagger": "2.0", "paths": {}}'))
    response = client.get("/spec/demo-orders", headers=_valid(_token(client)))
    assert response.status_code == 200


def test_the_spec_path_without_a_leading_slash_is_joined():
    """Fails if an openapiPath without a leading slash is not joined to the port with one."""
    services = (dataclasses.replace(SERVICES[0], openapi_path="openapi.json"),)
    client, calls = _setup(handler=_answer(200, json.dumps(SPEC).encode()), services=services)
    response = client.get("/spec/demo-orders", headers=_valid(_token(client)))
    assert response.status_code == 200
    assert str(calls[0].url).endswith(":18080/openapi.json")


@pytest.mark.parametrize(
    ("headers", "peer"),
    [
        ("missing", "127.0.0.1"),
        ("wrong", "127.0.0.1"),
        ("valid", "192.0.2.10"),
        ("foreign-host", "127.0.0.1"),
        ("cross-site", "127.0.0.1"),
    ],
)
def test_the_spec_route_refuses_what_the_relay_refuses(headers, peer):
    """Fails if the spec route and the relay disagree on a refusal, or either calls upstream."""
    client, calls = _setup()
    token = _token(client)
    sent = {
        "missing": {},
        "wrong": {"x-portdeck-token": "wrong"},
        "valid": _valid(token),
        "foreign-host": _valid(token) | {"host": "evil.example:9123"},
        "cross-site": _valid(token) | {"sec-fetch-site": "cross-site"},
    }[headers]
    caller = TestClient(client.app, base_url="http://127.0.0.1:9123", client=(peer, 50000))
    spec = caller.get("/spec/demo-orders", headers=sent)
    relayed = caller.get("/proxy/demo-orders/x", headers=sent)
    assert spec.status_code == relayed.status_code == 403
    assert calls == []


def test_a_denied_context_is_refused_by_the_spec_route_and_the_relay():
    """Fails if a service whose context matches the deny-list reaches upstream on either route."""
    settings = Settings(port=9123, registry_path=Path("/nonexistent"), context_deny=("demo-*",))
    client, calls = _setup(settings=settings)
    token = _token(client)
    for path in ["/spec/demo-orders", "/proxy/demo-orders/x"]:
        response = client.get(path, headers=_valid(token))
        assert response.status_code == 403
        assert "'demo-*'" in response.text
    assert calls == []


def test_an_unreachable_spec_names_the_service_and_port():
    """Fails if a connection error on the spec fetch is not one readable 502 line."""

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    text, calls = _spec_error(fail)
    assert "127.0.0.1:18080" in text
    assert len(calls) == 1


def test_an_upstream_error_status_gives_a_502_naming_it():
    """Fails if a non-2xx spec answer is passed through instead of one readable 502 line."""
    text, _ = _spec_error(_answer(500, b"boom"))
    assert "500" in text


def test_a_non_json_spec_gives_a_502():
    """Fails if a body that is not JSON is returned as a spec."""
    text, _ = _spec_error(_answer(200, b"<html>not a spec</html>"), SPEC_FINAL_STATUS)
    assert "not a JSON document" in text


@pytest.mark.parametrize("body", [b'{"paths": {}}', b"[1]", b'{"openapi": 3}'])
def test_a_json_body_without_a_version_gives_a_502(body):
    """Fails if JSON declaring no openapi or swagger version string is returned as a spec."""
    text, _ = _spec_error(_answer(200, body), SPEC_FINAL_STATUS)
    assert "declares no openapi or swagger version" in text


def test_the_spec_route_gives_404_for_an_unknown_service():
    """Fails if a spec fetch for a service not in the registry calls upstream or is not 404."""
    client, calls = _setup()
    response = client.get("/spec/no-such-service", headers=_valid(_token(client)))
    assert response.status_code == 404
    assert response.text == "unknown service: no-such-service"
    assert calls == []


def test_the_spec_route_copies_no_upstream_header():
    """Fails if the spec response carries the upstream's allow-origin or cookie headers."""
    headers = {"access-control-allow-origin": "*", "set-cookie": "s=1"}
    client, _ = _setup(handler=_answer(200, json.dumps(SPEC).encode(), headers))
    response = client.get("/spec/demo-orders", headers=_valid(_token(client)))
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert "set-cookie" not in response.headers


def test_the_spec_route_accepts_only_get():
    """Fails if a POST to the spec route is answered by anything but 405 or calls upstream."""
    client, calls = _setup()
    response = client.post("/spec/demo-orders", headers=_valid(_token(client), "POST"))
    assert response.status_code == 405
    assert calls == []


def _configs(page: str) -> list:
    start = '<script id="portdeck-config" type="application/json">'
    return json.loads(page.split(start, 1)[1].split("</script>", 1)[0])


def test_the_root_page_loads_the_pinned_scalar_build():
    """Fails if the page does not load the pinned viewer from its own route with the fixed checksum."""
    client, _ = _setup()
    page = client.get("/").text
    tag = f'<script src="{VIEWER_ROUTE}" integrity="{SCALAR_INTEGRITY}"></script>'
    assert tag in page
    assert SCALAR_INTEGRITY == (
        "sha384-+7ESN8b9Ljg46TCYKedZUlhF/wfZbOt78aV/DtoU3anEElh8Q2eXsyhQ9W5lAZD4"
    )
    assert "@scalar/api-reference@" not in page
    assert "latest" not in page
    assert "not built yet" not in page


def test_the_viewer_the_page_names_matches_the_page_checksum():
    """Fails if the file the page's script tag names does not have the checksum that tag pins."""
    client, calls = _setup()
    page = client.get("/").text
    tag = "<script src=" + page.split("<script src=", 1)[1].split(">", 1)[0]
    src = tag.split(' src="', 1)[1].split('"', 1)[0]
    integrity = tag.split(' integrity="', 1)[1].split('"', 1)[0]
    response = client.get(src, headers={"sec-fetch-site": "same-origin"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    algorithm, _, expected = integrity.partition("-")
    assert algorithm == "sha384"
    digest = base64.b64encode(hashlib.sha384(response.content).digest()).decode("ascii")
    assert digest == expected
    assert calls == []


@pytest.mark.parametrize("origin", [{}, {"origin": "http://127.0.0.1:9123"}])
def test_the_viewer_route_serves_the_packaged_bytes(origin):
    """Fails if the page's own request does not get the packaged file as it is on disk."""
    client, calls = _setup()
    response = client.get(VIEWER_ROUTE, headers={"sec-fetch-site": "same-origin"} | origin)
    assert response.status_code == 200
    same = response.content == VIEWER_FILE.read_bytes()
    assert same
    assert response.headers["content-type"].startswith("text/javascript")
    assert "access-control-allow-origin" not in response.headers
    assert calls == []


@pytest.mark.parametrize(
    ("headers", "with_token"),
    [
        ({}, False),
        ({"origin": "http://127.0.0.1:9123"}, False),
        ({}, True),
        ({"sec-fetch-site": "cross-site"}, False),
        ({"sec-fetch-site": "same-site"}, False),
        ({"sec-fetch-site": "none"}, False),
        ({"sec-fetch-site": "same-origin", "origin": "https://evil.example"}, False),
        ({"origin": "https://evil.example"}, False),
        ({"sec-fetch-site": "same-origin", "host": "evil.example:9123"}, False),
    ],
    ids=[
        "no-headers",
        "own-origin-only",
        "token-only",
        "cross-site",
        "same-site",
        "none",
        "same-origin-foreign-origin",
        "foreign-origin-only",
        "foreign-host",
    ],
)
def test_the_viewer_route_refuses_all_but_the_page(headers, with_token):
    """Fails if a request not shown to be the page's own gets the viewer or a long refusal."""
    client, calls = _setup()
    if with_token:
        headers = headers | _valid(_token(client))
    response = client.get(VIEWER_ROUTE, headers=headers)
    assert response.status_code == 403
    assert response.headers["x-portdeck-refused"] == "1"
    short = len(response.content) < 200
    assert short
    assert response.text.startswith("refused: ")
    assert len(response.text.splitlines()) == 1
    assert calls == []


def test_the_viewer_route_refuses_a_non_loopback_client():
    """Fails if a client not on 127.0.0.1 is served the viewer."""
    client, calls = _setup()
    remote = TestClient(client.app, base_url="http://127.0.0.1:9123", client=("192.0.2.10", 50000))
    response = remote.get(VIEWER_ROUTE, headers={"sec-fetch-site": "same-origin"})
    assert response.status_code == 403
    short = len(response.content) < 200
    assert short
    assert response.text == "refused: client is not loopback"
    assert calls == []


def test_the_viewer_and_its_licence_are_in_the_wheel_package():
    """Fails if the viewer or its licence notice leaves the one package the wheel is built from."""
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = project["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert wheel == {"packages": ["src/portdeck"]}
    licence = VIEWER_FILE.with_name("LICENSE")
    for path in (VIEWER_FILE, licence):
        assert path.is_file()
        assert path.resolve().is_relative_to(root / "src" / "portdeck")
    notice = licence.read_text(encoding="utf-8")
    assert "MIT License" in notice
    assert "Copyright (c) 2023-present Scalar" in notice


def test_one_configuration_per_registered_service(tmp_path):
    """Fails if the page does not hold one configuration per registry service, in file order."""
    names = [("demo-orders", "dev", 18080), ("sample-billing", "staging", 18081)]
    path = tmp_path / "services.toml"
    path.write_text(
        "".join(
            "[[services]]\n"
            f'name = "{name}"\n'
            'context = "demo-cluster"\n'
            'namespace = "demo"\n'
            f'target = "svc/{name}"\n'
            "remotePort = 8080\n"
            f"localPort = {port}\n"
            'openapiPath = "/openapi.json"\n'
            f'environment = "{environment}"\n'
            "readOnly = false\n\n"
            for name, environment, port in names
        )
    )
    client, _ = _setup(services=load_registry(path))
    configs = _configs(client.get("/").text)
    assert [c["title"] for c in configs] == ["demo-orders (dev)", "sample-billing (staging)"]
    for config, (name, _, _) in zip(configs, names, strict=True):
        assert config["url"] == f"http://127.0.0.1:9123/spec/{name}"
        assert config["servers"] == [{"url": f"http://127.0.0.1:9123/proxy/{name}"}]


def test_with_no_services_the_page_shows_an_empty_list():
    """Fails if an empty registry does not give an empty configuration list and the message."""
    client, _ = _setup(services=())
    response = client.get("/")
    assert response.status_code == 200
    assert _configs(response.text) == []
    assert EMPTY_CARD_ELEMENT in response.text


def test_every_configuration_opens_the_form_view_and_sends_the_token():
    """Fails if a configuration loses the form view or the page stops sending the token."""
    client, _ = _setup(handler=_answer(200, json.dumps(SPEC).encode()))
    page = client.get("/").text
    for config in _configs(page):
        assert config["defaultRequestBodyView"] == "form"
        assert config["telemetry"] is False
        assert config["persistAuth"] is False
        assert config["agent"] == {"disabled": True}
    assert f'"{TOKEN_HEADER}"' in page and f'"{REQUEST_HEADER}"' in page
    assert "window.location.origin" in page
    token = _token(client)
    assert client.get("/spec/demo-orders", headers=_valid(token)).status_code == 200
    assert page.count(token) == 1


def test_every_configuration_turns_off_the_developer_toolbar():
    """Fails if any configuration lets the Scalar toolbar offer Share, Deploy or Generate SDK."""
    client, _ = _setup()
    configs = _configs(client.get("/").text)
    assert len(configs) == len(SERVICES)
    for config in configs:
        assert config["showDeveloperTools"] == "never"
        assert "showToolbar" not in config


def _fonts_left_on(configs: list) -> list:
    return [c.get("title") for c in configs if c.get("withDefaultFonts") is not False]


def test_every_configuration_turns_off_the_default_fonts():
    """Fails if any configuration leaves Scalar's default fonts on, or the page holds none."""
    client, _ = _setup()
    configs = _configs(client.get("/").text)
    assert configs, "the served page holds no renderer configuration"
    assert len(configs) == len(SERVICES)
    assert _fonts_left_on(configs) == []


def test_the_default_fonts_check_names_the_offending_configuration():
    """Fails if a configuration with default fonts on, or with the setting unset, passes."""
    page = _setup()[0].get("/").text
    on = _configs(page)
    on[1]["withDefaultFonts"] = True
    unset = _configs(page)
    del unset[0]["withDefaultFonts"]
    assert _fonts_left_on(on) == [f"sample-billing (staging) {READ_ONLY_MARK}"]
    assert _fonts_left_on(unset) == ["demo-orders (dev)"]


def test_the_design_names_the_developer_toolbar_setting():
    """Fails if docs/DESIGN.md stops recording why the developer toolbar is off."""
    design = (Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md").read_text()
    section = design.split("### Data stays on the machine", 1)[1].split("\n## ", 1)[0]
    assert "`showDeveloperTools: 'never'`" in section
    for action in ["Share", "Deploy", "Generate SDK"]:
        assert action in section


def test_the_page_sets_no_hosted_proxy():
    """Fails if the page configures Scalar's hosted proxy in any form."""
    client, _ = _setup()
    page = client.get("/").text
    assert "proxyUrl" not in page
    assert "proxy.scalar.com" not in page
    assert all("proxy" not in c and "proxyUrl" not in c for c in _configs(page))


def test_the_page_carries_no_kubernetes_detail_or_credential():
    """Fails if the page shows a context, target, local port, deny pattern or credential."""
    settings = dataclasses.replace(SETTINGS, context_deny=("prod-*",))
    client, _ = _setup(settings=settings)
    page = client.get("/").text
    for detail in [
        "demo-cluster", "svc/demo-orders", "prod-*", "18080", "18081", "kubeconfig", "Bearer",
        "Authorization",
    ]:
        assert detail not in page


def test_service_names_are_escaped_in_the_page():
    """Fails if a service name can close the config script, inject markup or take the token."""
    name = 'demo"<b>&\'</script>__TOKEN__'
    services = (dataclasses.replace(SERVICES[0], name=name),)
    client, _ = _setup(services=services)
    page = client.get("/").text
    assert name not in page
    assert page.count("</script>") == 9
    configs = _configs(page)
    assert configs[0]["title"] == f"{name} (dev)"
    assert configs[0]["url"].endswith(quote(name, safe=""))


def _local(tmp_path: Path, body: bytes | None, service: Service = SERVICES[0]) -> Service:
    if body is not None:
        (tmp_path / "spec.json").write_bytes(body)
    return dataclasses.replace(service, openapi_path=None, openapi_file=tmp_path / "spec.json")


def _local_spec(service: Service, settings: Settings = SETTINGS):
    client, calls = _setup(settings=settings, services=(service,))
    response = client.get(f"/spec/{service.name}", headers=_valid(_token(client)))
    return response, calls


def test_a_local_document_answers_as_the_fetched_one(tmp_path):
    """Fails if a local document answers differently from the same document fetched, or fetches."""
    body = json.dumps(SPEC).encode()
    fetched_client, _ = _setup(handler=_answer(200, body))
    fetched = fetched_client.get("/spec/demo-orders", headers=_valid(_token(fetched_client)))
    local, calls = _local_spec(_local(tmp_path, body))
    assert fetched.status_code == local.status_code == 200
    assert fetched.content == local.content
    assert fetched.headers["content-type"] == local.headers["content-type"]
    assert fetched.headers["cache-control"] == local.headers["cache-control"]
    assert calls == []


def test_the_page_is_the_same_for_a_local_or_served_document(tmp_path):
    """Fails if the page tells a local-document service apart from a served one."""
    local = _local(tmp_path, json.dumps(SPEC).encode())
    served = _page("t", (SERVICES[0],), "127.0.0.1:9123", end_leftovers=False)
    assert _page("t", (local,), "127.0.0.1:9123", end_leftovers=False) == served


def test_a_local_document_service_passes_the_same_request_checks(tmp_path):
    """Fails if a local-document service skips the read-only rule or the token check."""
    billing = _local(tmp_path, json.dumps(SPEC).encode(), SERVICES[1])
    for services in [SERVICES, (SERVICES[0], billing)]:
        client, calls = _setup(services=services)
        token = _token(client)
        post = client.post("/proxy/sample-billing/x", headers=_valid(token, "POST"))
        assert post.status_code == 405
        assert client.get("/spec/sample-billing").status_code == 403
        assert calls == []


def test_a_missing_local_document_gives_one_line(tmp_path):
    """Fails if a missing local document does not answer one line naming the service."""
    response, calls = _local_spec(_local(tmp_path, None))
    assert response.status_code == SPEC_FINAL_STATUS
    assert "demo-orders" in response.text and "local document not found" in response.text
    assert "\n" not in response.text
    assert calls == []


def test_an_unreadable_local_document_gives_one_line(tmp_path):
    """Fails if an unreadable local document does not answer one line."""
    service = dataclasses.replace(SERVICES[0], openapi_path=None, openapi_file=tmp_path)
    response, calls = _local_spec(service)
    assert response.status_code == SPEC_FINAL_STATUS
    assert "cannot read local document" in response.text
    assert "\n" not in response.text
    assert calls == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"<html>", "the local document is not a JSON document"),
        (b'{"paths": {}}', "the document declares no openapi or swagger version"),
    ],
)
def test_an_invalid_local_document_gives_one_line(tmp_path, body, message):
    """Fails if a local document skips the validation a fetched one passes."""
    response, calls = _local_spec(_local(tmp_path, body))
    assert response.status_code == SPEC_FINAL_STATUS
    assert message in response.text
    assert "\n" not in response.text
    assert calls == []


def test_a_denied_context_refuses_a_local_document(tmp_path):
    """Fails if a local document is served for a service whose context is denied."""
    settings = dataclasses.replace(SETTINGS, context_deny=("demo-*",))
    response, calls = _local_spec(_local(tmp_path, json.dumps(SPEC).encode()), settings)
    assert response.status_code == 403
    assert calls == []


def test_an_encoded_question_mark_stays_in_the_relayed_path():
    """Fails if an encoded question mark in the path is relayed as a query separator."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/files/a%3Fb/meta", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0].url.raw_path == b"/files/a%3Fb/meta"
    assert calls[0].url.query == b""


def test_an_encoded_question_mark_keeps_the_real_query():
    """Fails if an encoded question mark in the path disturbs the real query."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/files/a%3Fb?x=1", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0].url.raw_path == b"/files/a%3Fb?x=1"
    assert calls[0].url.query == b"x=1"


def test_an_encoded_hash_keeps_the_path_tail():
    """Fails if an encoded hash in the path truncates the relayed path."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/files/a%23b/tail", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0].url.raw_path == b"/files/a%23b/tail"
    assert calls[0].url.query == b""


def test_a_plain_path_relays_unchanged():
    """Fails if a plain path is not relayed byte for byte to the local port."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/orders/7", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert str(calls[0].url) == "http://127.0.0.1:18080/orders/7"
    assert calls[0].url.raw_path == b"/orders/7"


def test_a_real_query_relays_in_order():
    """Fails if a real query is not relayed with its parameters in their sent order."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders/orders?b=2&a=1&b=3", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0].url.raw_path == b"/orders?b=2&a=1&b=3"
    assert calls[0].url.query == b"b=2&a=1&b=3"


def test_an_encoded_service_segment_does_not_shift_the_split():
    """Fails if an encoded character in the service segment moves the path split."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo%2Dorders/files/a%3Fb", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0].url.raw_path == b"/files/a%3Fb"
    assert str(calls[0].url).startswith("http://127.0.0.1:18080/")


def test_an_encoded_slash_in_the_service_segment_keeps_todays_split():
    """Fails if an encoded slash in the service segment does not fall back to the decoded path."""
    client, calls = _setup()
    token = _token(client)
    response = client.get("/proxy/demo-orders%2Ffiles/a%3Fb", headers=_valid(token))
    assert response.status_code == 200
    assert len(calls) == 1
    assert str(calls[0].url) == "http://127.0.0.1:18080/files/a?b"
