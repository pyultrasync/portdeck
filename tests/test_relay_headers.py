"""The relay drops browser, proxy, forwarding and per-connection headers for every service.

No network is used: the app runs under TestClient and upstream calls reach a mock transport. One
test runs the real server on a Unix socket file in its temporary directory, never on a port.
"""

import asyncio
from pathlib import Path

import httpx
import pytest
import uvicorn
from starlette.datastructures import Headers
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import REQUEST_HEADER, TOKEN_HEADER, _outbound_headers, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
DEMO_ORDERS = Service(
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
SAMPLE_BILLING = Service(
    name="sample-billing",
    context="demo-cluster",
    namespace="demo",
    target="svc/sample-billing",
    remote_port=8000,
    local_port=18081,
    openapi_path="/openapi.json",
    environment="staging",
    read_only=True,
)
SERVICES = (DEMO_ORDERS, SAMPLE_BILLING)
BODY = b'{"a":1}'


def _setup():
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    app = build_app(SERVICES, SETTINGS, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _relay(extra: dict[str, str]):
    client, calls = _setup()
    headers = {
        TOKEN_HEADER: _token(client),
        REQUEST_HEADER: "1",
        "sec-fetch-site": "same-origin",
        **extra,
    }
    response = client.post("/proxy/demo-orders/orders", headers=headers, content=BODY)
    return response, calls


def test_browser_proxy_forwarded_and_hop_headers_are_dropped():
    """Fails if a browser, proxy, forwarding or per-connection header reaches the service."""
    sent = {
        "Origin": "http://127.0.0.1:9123",
        "Referer": "http://127.0.0.1:9123/",
        "Sec-Fetch-Mode": "cors",
        "Sec-Ch-Ua": '"Demo";v="1"',
        "Proxy-Authorization": "Basic ZGVtbzpkZW1v",
        "Forwarded": "for=127.0.0.1",
        "X-Forwarded-For": "127.0.0.1",
        "X-Forwarded-Host": "demo.example",
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Port": "443",
        "Connection": "keep-alive, X-Hop-Custom",
        "Keep-Alive": "timeout=5",
        "Proxy-Connection": "keep-alive",
        "TE": "trailers",
        "Trailer": "X-Demo",
        "Upgrade": "h2c",
        "X-Hop-Custom": "1",
    }
    response, calls = _relay(sent)
    assert response.status_code == 200
    assert len(calls) == 1
    for name in [*sent, "sec-fetch-site", "connection"]:
        assert name not in calls[0].headers, name


def test_kept_headers_reach_the_service_unchanged():
    """Fails if a kept header or the body is changed or lost on the way to the service."""
    sent = {
        "Authorization": "Bearer demo-token",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Language": "en",
        "User-Agent": "demo-agent/1",
        "X-Request-Id": "req-1",
    }
    response, calls = _relay(sent)
    assert response.status_code == 200
    assert len(calls) == 1
    for name, value in sent.items():
        assert calls[0].headers[name] == value, name
    assert calls[0].content == BODY


def test_token_request_header_and_cookie_still_dropped():
    """Fails if the portdeck token, request header or a cookie reaches the service."""
    response, calls = _relay({"Cookie": "session=demo"})
    assert response.status_code == 200
    assert len(calls) == 1
    for name in (TOKEN_HEADER, REQUEST_HEADER, "cookie"):
        assert name not in calls[0].headers, name


def test_mixed_case_names_are_dropped():
    """Fails if a dropped header name survives because of its letter case."""
    sent = {
        "ORIGIN": "http://127.0.0.1:9123",
        "x-forwarded-for": "127.0.0.1",
        "SEC-CH-UA": '"Demo";v="1"',
        "X-FORWARDED-HOST": "demo.example",
    }
    response, calls = _relay(sent)
    assert response.status_code == 200
    assert len(calls) == 1
    for name in sent:
        assert name not in calls[0].headers, name
    raw = [
        (b"ORIGIN", b"x"),
        (b"Sec-Fetch-Site", b"same-origin"),
        (b"X-Forwarded-For", b"1"),
        (b"CONNECTION", b"X-Hop"),
        (b"X-Hop", b"1"),
        (b"X-Request-Id", b"r1"),
    ]
    assert _outbound_headers(Headers(raw=raw)) == [("X-Request-Id", "r1")]


def test_connection_listing_never_drops_kept_headers():
    """Fails if a Connection listing removes a kept header or keeps a listed custom one."""
    kept = {
        "Authorization": "Bearer demo-token",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Language": "en",
        "User-Agent": "demo-agent/1",
    }
    sent = {
        **kept,
        "Connection": "Authorization, Content-Type, Accept, Accept-Language, User-Agent, "
        "X-Hop-Custom",
        "X-Hop-Custom": "1",
    }
    response, calls = _relay(sent)
    assert response.status_code == 200
    assert len(calls) == 1
    for name, value in kept.items():
        assert calls[0].headers[name] == value, name
    assert "X-Hop-Custom" not in calls[0].headers


@pytest.mark.parametrize("name", ["sample-billing", "demo-orders"])
def test_read_only_service_get_drops_the_same_headers(name):
    """Fails if the header drop depends on the service or on its read-only mark."""
    client, calls = _setup()
    headers = {
        TOKEN_HEADER: _token(client),
        "Origin": "http://127.0.0.1:9123",
        "X-Forwarded-For": "127.0.0.1",
    }
    response = client.get(f"/proxy/{name}/orders", headers=headers)
    assert response.status_code == 200
    assert len(calls) == 1
    assert "origin" not in calls[0].headers
    assert "x-forwarded-for" not in calls[0].headers


def test_the_design_records_the_dropped_headers():
    """Fails if docs/DESIGN.md does not record the dropped headers and that no setting exists."""
    design = (Path(__file__).parents[1] / "docs" / "DESIGN.md").read_text()
    assert "`X-Forwarded-*` header" in design
    assert "with no setting" in design


def test_service_date_and_server_headers_arrive_once_through_the_running_server(
    tmp_path, monkeypatch
):
    """Fails if the server portdeck starts adds a date or server header to a relayed answer, or
    the service's own value is changed or lost."""
    sent = [("Date", "Tue, 01 Jan 2030 00:00:00 GMT"), ("Server", "demo-orders/1")]
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=sent))
    app = build_app(SERVICES, SETTINGS, transport=transport)

    async def from_loopback(scope, receive, send):
        """A Unix socket has no peer address, so give each request the loopback one."""
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: started.append((args, kwargs)))
    cli._run_server(from_loopback, "127.0.0.1", 9123)
    [(args, kwargs)] = started
    monkeypatch.chdir(tmp_path)  # a relative name keeps the socket path under the OS length limit
    config = uvicorn.Config(*args, **kwargs, uds="server.sock", log_config=None)

    async def exchange() -> httpx.Response:
        server = uvicorn.Server(config)
        serving = asyncio.create_task(server.serve())
        while not server.started:
            assert not serving.done()
            await asyncio.sleep(0.01)
        try:
            async with httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(uds="server.sock"),
                base_url="http://127.0.0.1:9123",
            ) as client:
                page = (await client.get("/")).text
                token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
                return await client.get("/proxy/demo-orders/orders", headers={TOKEN_HEADER: token})
        finally:
            server.should_exit = True
            await serving

    response = asyncio.run(exchange())
    assert response.status_code == 200
    assert response.headers.get_list("date") == ["Tue, 01 Jan 2030 00:00:00 GMT"]
    assert response.headers.get_list("server") == ["demo-orders/1"]
