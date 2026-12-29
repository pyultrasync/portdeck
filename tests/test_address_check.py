"""The typed address check: unregistered addresses asked for their API document, held in-process.

No socket is opened, no name is resolved and no TLS connection is made: every upstream call
reaches an httpx.MockTransport, the app runs under TestClient, and kubectl is reached only
through the one fake in tests/conftest.py. Every name and host here is invented.
"""

import asyncio
import dataclasses
import inspect
import json
import ssl
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, proxy
from portdeck.proxy import (
    ADDRESS_CHECK_INVALID,
    ADDRESS_CHECK_LIMIT,
    ADDRESS_CHECK_PATH,
    ADDRESS_OWN,
    ADDRESS_RESULT_KEYS,
    HOST_REFUSAL,
    METHOD_REFUSAL,
    PROBE_PATHS,
    TYPED_VISIT_REFUSAL,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
OWN_PORT = 9123
LEDGER = "http://ledger.invented.test:8443/"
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
        name="invented-ledger",
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=True,
        address=LEDGER,
    ),
)
OFF = Settings(
    port=OWN_PORT,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
ON = dataclasses.replace(OFF, page_discovery=True)


def _document(title="Invented Orders", version="2.1"):
    return {"openapi": "3.1.0", "info": {"title": title, "version": version}, "paths": {}}


def _json(document) -> httpx.Response:
    return httpx.Response(
        200, content=json.dumps(document).encode(), headers={"content-type": "application/json"}
    )


def _by_path(answers):
    def handler(request: httpx.Request) -> httpx.Response:
        return answers.get(request.url.path, httpx.Response(404))

    return handler


def _raises(error):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def _cert_error(request: httpx.Request) -> httpx.Response:
    try:
        raise ssl.SSLCertVerificationError("invented: certificate verify failed")
    except ssl.SSLCertVerificationError as cause:
        raise httpx.ConnectError("invented certificate failure") from cause


def _recorder(handler, calls):
    async def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if handler is None:
            return httpx.Response(404)
        answer = handler(request)
        return await answer if inspect.isawaitable(answer) else answer

    return record


def _run(typed, handler=None, services=SERVICES, own_port=OWN_PORT):
    calls = []
    transport = httpx.MockTransport(_recorder(handler, calls))
    results = asyncio.run(proxy.check_addresses(typed, services, own_port, transport))
    return results, calls


def _setup(handler=None, settings: Settings = ON, spec_probe=True, services_file=None):
    calls = []
    app = build_app(
        SERVICES,
        settings,
        transport=httpx.MockTransport(_recorder(handler, calls)),
        spec_probe=spec_probe,
        services_file=services_file,
    )
    client = TestClient(app, base_url=f"http://127.0.0.1:{OWN_PORT}", client=("127.0.0.1", 50000))
    return client, calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, body, path=ADDRESS_CHECK_PATH, **headers) -> httpx.Response:
    sent = {"x-portdeck-token": _token(client), "x-portdeck-request": "1"} | headers
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return client.post(path, content=content, headers=sent)


def test_a_bare_port_is_a_loopback_address():
    """Fails if a bare port is not asked at 127.0.0.1 on that port."""
    (result,), calls = _run(["18090"])
    assert result["address"] == "http://127.0.0.1:18090"
    assert calls
    assert all(c.url.host == "127.0.0.1" and c.url.port == 18090 for c in calls)


def test_a_missing_scheme_gets_http_and_a_scheme_is_kept():
    """Fails if an address with no scheme is not given http://, or a given scheme changes."""
    results, _ = _run(["api.invented.test:8443/base", "https://api.invented.test"])
    assert [r["address"] for r in results] == [
        "http://api.invented.test:8443/base",
        "https://api.invented.test",
    ]


@pytest.mark.parametrize(
    ("handler", "state"),
    [
        (_by_path({PROBE_PATHS[0]: _json(_document())}), "found"),
        (None, "no-document"),
        (
            lambda request: httpx.Response(
                200, content=b"<html></html>", headers={"content-type": "text/html"}
            ),
            "web-page",
        ),
        (_raises(httpx.ConnectError("invented refusal")), "refused"),
        (_cert_error, "untrusted-certificate"),
    ],
)
def test_each_state_is_answered(handler, state):
    """Fails if an address's answer is not qualified into its state."""
    (result,), _ = _run(["https://api.invented.test"], handler)
    assert result["state"] == state
    if state == "found":
        assert (result["path"], result["title"], result["version"]) == (
            PROBE_PATHS[0],
            "Invented Orders",
            "2.1",
        )
    else:
        assert (result["path"], result["title"], result["version"]) == (None, None, None)


def test_names_are_unique_among_results_and_registered_services():
    """Fails if two results, or a result and a registered service, share a proposed name."""
    handler = _by_path({PROBE_PATHS[0]: _json(_document())})
    typed = ["a.invented.test", "b.invented.test"]
    results, _ = _run(typed, handler)
    assert [r["name"] for r in results] == ["invented-orders", "invented-orders-2"]
    taken = SERVICES + (dataclasses.replace(SERVICES[0], name="invented-orders"),)
    results, _ = _run(typed, handler, services=taken)
    assert [r["name"] for r in results] == ["invented-orders-2", "invented-orders-3"]
    assert not {r["name"] for r in results} & {s.name for s in taken}


def test_a_result_with_no_title_is_named_from_host_and_port():
    """Fails if a no-document result is not named from its host and port."""
    (result,), _ = _run(["api.invented.test:8443"])
    assert result["name"] == "api-invented-test-8443"


def test_a_refused_address_is_never_asked_nor_echoed():
    """Fails if a credential-bearing or own address is asked, echoed or not refused."""
    secret = "http://invented-user:invented-secret@api.invented.test"
    results, calls = _run([secret, str(OWN_PORT), f"http://localhost:{OWN_PORT}"])
    assert calls == []
    assert [r["state"] for r in results] == ["invalid"] * 3
    assert all(r["address"] is None and r["name"] is None for r in results)
    assert results[0]["reason"] == "address must not carry a user name or password"
    assert [r["reason"] for r in results[1:]] == [ADDRESS_OWN, ADDRESS_OWN]
    assert "invented-secret" not in json.dumps(results)
    assert "invented-user" not in json.dumps(results)


def test_more_than_the_limit_asks_nothing():
    """Fails if a twenty-first address is accepted, or the twenty are not all answered."""
    typed = [f"h{i}.invented.test" for i in range(ADDRESS_CHECK_LIMIT + 1)]
    with pytest.raises(ValueError):
        _run(typed)
    results, calls = _run(typed[:ADDRESS_CHECK_LIMIT])
    assert len(results) == ADDRESS_CHECK_LIMIT
    assert {c.url.host for c in calls} <= {f"h{i}.invented.test" for i in range(20)}


def test_every_call_is_a_bare_get_at_a_probe_path_and_follows_no_redirect():
    """Fails if a call carries a credential header, leaves PROBE_PATHS or follows a redirect."""
    redirect = httpx.Response(302, headers={"location": "/invented-elsewhere"})
    (result,), calls = _run(["api.invented.test"], lambda request: redirect)
    assert result["state"] == "no-document"
    assert calls
    for call in calls:
        assert call.method == "GET"
        assert call.url.path in PROBE_PATHS
        for header in ("authorization", "cookie", "x-portdeck-token"):
            assert header not in call.headers
    assert "/invented-elsewhere" not in [c.url.path for c in calls]


def test_registered_is_true_only_for_a_registered_address():
    """Fails if a registered address entry's address is not marked registered, or another is."""
    results, _ = _run(["ledger.invented.test:8443", "other.invented.test"])
    assert [r["registered"] for r in results] == [True, False]


def test_the_registered_probe_still_answers_refused_for_a_certificate_error():
    """Fails if the registered service probe starts answering untrusted-certificate."""
    client, _ = _setup(_cert_error)
    answer = client.post(
        "/probe/demo-orders",
        headers={"x-portdeck-token": _token(client), "x-portdeck-request": "1"},
    )
    assert answer.json() == {"state": "refused"}


def test_the_route_writes_nothing_and_runs_no_kubectl(tmp_path, kubectl):
    """Fails if the check touches the services file or kubectl."""
    services_file = tmp_path / "services.toml"
    services_file.write_bytes(b"# invented services file\n")
    before = services_file.read_bytes()
    client, _ = _setup(services_file=services_file)
    assert _post(client, {"addresses": ["api.invented.test"]}).status_code == 200
    assert kubectl.calls == []
    assert services_file.read_bytes() == before


def test_the_route_answers_the_core_results():
    """Fails if the route's results differ from the core's for the same input."""
    handler = _by_path({PROBE_PATHS[0]: _json(_document())})
    typed = ["api.invented.test", "18090", "ftp://api.invented.test"]
    client, _ = _setup(handler)
    answer = _post(client, {"addresses": typed})
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    results = answer.json()["results"]
    assert results == _run(typed, handler)[0]
    assert all(list(r) == list(ADDRESS_RESULT_KEYS) for r in results)


@pytest.mark.parametrize(
    ("change", "status", "text"),
    [
        ({"x-portdeck-request": ""}, 403, "refused: missing x-portdeck-request header"),
        ({"x-portdeck-token": "invented-wrong"}, 403, "refused: missing or wrong token"),
        ({"host": "invented.test:9123"}, 403, HOST_REFUSAL),
        ({"sec-fetch-site": "cross-site"}, 403, "refused: cross-site request"),
        ({"sec-fetch-site": "none"}, 403, TYPED_VISIT_REFUSAL),
    ],
)
def test_the_route_runs_the_request_checks(change, status, text):
    """Fails if a request failing a shared check reaches any address."""
    client, calls = _setup()
    answer = _post(client, {"addresses": ["api.invented.test"]}, **change)
    assert answer.status_code == status
    assert answer.text.startswith(text)
    assert calls == []


def test_a_non_loopback_client_is_refused():
    """Fails if a client off loopback reaches any address."""
    client, calls = _setup()
    token = _token(client)
    outside = TestClient(client.app, base_url=f"http://127.0.0.1:{OWN_PORT}",
                         client=("192.0.2.7", 50000))
    answer = outside.post(
        ADDRESS_CHECK_PATH,
        content=json.dumps({"addresses": ["api.invented.test"]}).encode(),
        headers={"x-portdeck-token": token, "x-portdeck-request": "1"},
    )
    assert answer.status_code == 403
    assert calls == []


def test_get_is_refused():
    """Fails if the route answers a GET."""
    client, calls = _setup()
    answer = client.get(ADDRESS_CHECK_PATH)
    assert (answer.status_code, answer.text) == (405, METHOD_REFUSAL)
    assert calls == []


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        {},
        {"addresses": "api.invented.test"},
        {"addresses": []},
        {"addresses": [1]},
        {"addresses": [f"h{i}.invented.test" for i in range(ADDRESS_CHECK_LIMIT + 1)]},
    ],
)
def test_a_bad_body_is_refused_whole(body):
    """Fails if a body outside the shape is answered, or anything is asked for it."""
    client, calls = _setup()
    answer = _post(client, body)
    assert (answer.status_code, answer.text) == (422, ADDRESS_CHECK_INVALID)
    assert calls == []


@pytest.mark.parametrize(("settings", "spec_probe"), [(OFF, True), (ON, False)])
def test_the_route_is_unserved_without_the_probe(settings, spec_probe):
    """Fails if the route answers other than an unknown path while the probe is not served."""
    client, calls = _setup(settings=settings, spec_probe=spec_probe)
    body = {"addresses": ["api.invented.test"]}
    served = _post(client, body)
    unknown = _post(client, body, path="/invented-unknown")
    assert (served.status_code, served.text) == (unknown.status_code, unknown.text)
    assert (served.status_code, served.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert calls == []


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", str(OWN_PORT))
    for name in (
        "PORTDECK_CONTEXT_DENY",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_UP_DEFER_FORWARD",
    ):
        monkeypatch.delenv(name, raising=False)
    for name in ("PORTDECK_PAGE_FORWARD", "PORTDECK_PAGE_ADD_SERVICE", "PORTDECK_PAGE_DISCOVERY"):
        monkeypatch.setenv(name, "0")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _command(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_serves_the_route_and_serve_never_does(runs, kubectl, monkeypatch):
    """Fails if `up` does not serve the route with discovery on, or `serve` serves it."""
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "1")
    assert _command("up") == 0
    assert _command("serve") == 0
    up, serve = runs
    assert ADDRESS_CHECK_PATH in [r.path for r in up.routes]
    assert ADDRESS_CHECK_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def test_up_without_the_setting_serves_no_route(runs, kubectl):
    """Fails if `up` serves the route while PORTDECK_PAGE_DISCOVERY is off."""
    assert _command("up") == 0
    (up,) = runs
    assert ADDRESS_CHECK_PATH not in [r.path for r in up.routes]
    assert kubectl.calls == []


def test_the_design_describes_the_check():
    """Fails if docs/DESIGN.md stops describing the address check."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for marker in (
        "**address check**",
        "`POST /discovery/addresses`",
        "unregistered address typed into the address check",
        f"({proxy.ADDRESS_CHECK_LIMIT})",
    ):
        assert marker in design
