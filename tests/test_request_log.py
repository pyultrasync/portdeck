"""The request line: one per HTTP request, with time, method, path, status and duration.

No socket is opened: the app runs under TestClient, upstream calls reach a mock transport, and
RequestLog alone is driven by asyncio.run on hand-built scopes.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.proxy import RequestLog, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
)
NOW = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)


def _client(lines: list[str]) -> tuple[TestClient, str]:
    """A client on the app with request_log given, its token, and the token fetch's line cleared."""

    def upstream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok")

    app = build_app(
        SERVICES, SETTINGS, transport=httpx.MockTransport(upstream), request_log=lines.append
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    lines.clear()
    return client, token


def _drive(inner, scope) -> tuple[list[str], list[dict]]:
    """Run RequestLog around inner once, with the fake clock and fixed now."""
    lines: list[str] = []
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    wrapped = RequestLog(
        inner, emit=lines.append, clock=iter([10.0, 10.25]).__next__, now=lambda: NOW
    )
    asyncio.run(wrapped(scope, receive, send))
    return lines, sent


def test_one_request_gets_one_line_of_six_fields():
    """Fails if GET / does not write exactly one line of the pinned six fields."""
    lines: list[str] = []
    client, token = _client(lines)
    response = client.get("/", headers={"x-portdeck-token": token})
    assert response.status_code == 200
    assert len(lines) == 1
    fields = lines[0].split(" ")
    assert len(fields) == 6
    assert fields[0] == "request"
    assert datetime.fromisoformat(fields[1]).tzinfo is not None
    assert fields[2] == "GET"
    assert fields[3] == "/"
    assert fields[4] == "200"
    assert fields[5].endswith("ms")
    assert float(fields[5][: -len("ms")]) >= 0


@pytest.mark.parametrize(
    ("url", "path"),
    [
        ("/?token=secret&x=1", "/"),
        ("/proxy/demo-orders/a?token=secret", "/proxy/demo-orders/a"),
    ],
)
def test_the_line_never_carries_the_query(url, path):
    """Fails if a request's line carries its query string, or a request gets other than one line."""
    lines: list[str] = []
    client, token = _client(lines)
    client.get(url, headers={"x-portdeck-token": token})
    assert len(lines) == 1
    assert lines[0].split(" ")[3] == path
    for absent in ("?", "token", "secret", "x="):
        assert absent not in lines[0]


def test_the_line_has_the_exact_pinned_format():
    """Fails if the line's time, method, path, status or duration format changes."""

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    lines, sent = _drive(inner, {"type": "http", "method": "GET", "path": "/x"})
    assert lines == ["request 2026-01-02T03:04:05.678+00:00 GET /x 204 250.0ms"]
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]


def test_a_request_that_raises_gets_one_line_with_status_500():
    """Fails if a request that raises gets no line, two lines, a status other than 500, or its
    exception is swallowed."""
    lines: list[str] = []

    async def inner(scope, receive, send):
        raise RuntimeError("inner failed")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        raise AssertionError("nothing is sent")

    wrapped = RequestLog(
        inner, emit=lines.append, clock=iter([10.0, 10.25]).__next__, now=lambda: NOW
    )
    with pytest.raises(RuntimeError):
        asyncio.run(wrapped({"type": "http", "method": "GET", "path": "/x"}, receive, send))
    assert len(lines) == 1
    assert lines[0].endswith(" 500 250.0ms")


def test_a_lifespan_scope_passes_through_without_a_line():
    """Fails if a lifespan scope is not passed to the app unchanged, or writes a line."""
    seen: list[dict] = []

    async def inner(scope, receive, send):
        seen.append(scope)

    def emit(line: str) -> None:
        raise AssertionError("emit called")

    scope = {"type": "lifespan"}

    async def receive():
        return {"type": "lifespan.startup"}

    async def send(message):
        return None

    asyncio.run(RequestLog(inner, emit=emit)(scope, receive, send))
    assert seen == [scope]


def test_the_middleware_is_installed_only_when_request_log_is_given():
    """Fails if the app gains user middleware without request_log, or lacks it with one."""
    assert build_app(SERVICES, SETTINGS).user_middleware == []
    assert len(build_app(SERVICES, SETTINGS, request_log=lambda line: None).user_middleware) == 1


def test_a_request_refused_at_the_host_check_still_gets_one_line():
    """Fails if a request refused for its Host writes no line, two lines, or a non-4xx status."""
    lines: list[str] = []
    client, token = _client(lines)
    response = client.get(
        "/proxy/demo-orders/x", headers={"x-portdeck-token": token, "host": "evil.example:9123"}
    )
    assert response.status_code == 403
    assert len(lines) == 1
    status = lines[0].split(" ")[4]
    assert status.startswith("4") and len(status) == 3


def test_a_successful_status_poll_writes_no_line():
    """Fails if a GET /status that answers 200 writes a request line."""
    lines: list[str] = []
    client, token = _client(lines)
    response = client.get("/status", headers={"x-portdeck-token": token})
    assert response.status_code == 200
    assert lines == []


def test_a_refused_status_poll_still_writes_one_line():
    """Fails if a refused GET /status writes other than one line carrying its 403."""
    lines: list[str] = []
    client, _ = _client(lines)
    response = client.get("/status")
    assert response.status_code == 403
    assert len(lines) == 1
    assert lines[0].split(" ")[2:5] == ["GET", "/status", "403"]


@pytest.mark.parametrize("status", [404, 500, 503])
def test_a_failing_status_poll_still_writes_one_line(status):
    """Fails if a GET /status answering a non-2xx status writes other than its one line."""

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    lines, _ = _drive(inner, {"type": "http", "method": "GET", "path": "/status"})
    assert lines == [f"request 2026-01-02T03:04:05.678+00:00 GET /status {status} 250.0ms"]


def test_a_status_poll_that_raises_still_writes_one_line():
    """Fails if a GET /status that raises gets no line, or a status other than 500."""
    lines: list[str] = []

    async def inner(scope, receive, send):
        raise RuntimeError("inner failed")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        raise AssertionError("nothing is sent")

    wrapped = RequestLog(
        inner, emit=lines.append, clock=iter([10.0, 10.25]).__next__, now=lambda: NOW
    )
    scope = {"type": "http", "method": "GET", "path": "/status"}
    with pytest.raises(RuntimeError):
        asyncio.run(wrapped(scope, receive, send))
    assert len(lines) == 1
    assert lines[0].endswith(" 500 250.0ms")


def test_a_status_poll_that_raises_after_a_2xx_start_still_writes_one_line():
    """Fails if a GET /status that raises after starting a 200 answer writes no line."""
    lines: list[str] = []
    sent: list[dict] = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("inner failed")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    wrapped = RequestLog(
        inner, emit=lines.append, clock=iter([10.0, 10.25]).__next__, now=lambda: NOW
    )
    scope = {"type": "http", "method": "GET", "path": "/status"}
    with pytest.raises(RuntimeError):
        asyncio.run(wrapped(scope, receive, send))
    assert len(lines) == 1
    assert " GET /status 200 " in lines[0]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/status"),
        ("HEAD", "/status"),
        ("GET", "/status/"),
        ("GET", "/statusx"),
        ("GET", "/spec/status"),
    ],
)
def test_only_the_exact_status_poll_is_quiet(method, path):
    """Fails if a 200 request other than exactly GET /status writes no line."""

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    lines, _ = _drive(inner, {"type": "http", "method": method, "path": path})
    assert lines == [f"request 2026-01-02T03:04:05.678+00:00 {method} {path} 200 250.0ms"]


def test_a_successful_status_poll_with_a_query_writes_no_line():
    """Fails if a query string makes a successful GET /status write a line."""
    lines: list[str] = []
    client, token = _client(lines)
    response = client.get("/status?x=1", headers={"x-portdeck-token": token})
    assert response.status_code == 200
    assert lines == []


def test_a_non_status_route_keeps_its_line():
    """Fails if a successful relayed request loses its line or one of its six fields."""
    lines: list[str] = []
    client, token = _client(lines)
    response = client.get("/proxy/demo-orders/a", headers={"x-portdeck-token": token})
    assert response.status_code == 200
    assert len(lines) == 1
    fields = lines[0].split(" ")
    assert len(fields) == 6
    assert fields[0] == "request"
    assert datetime.fromisoformat(fields[1]).tzinfo is not None
    assert fields[2:5] == ["GET", "/proxy/demo-orders/a", "200"]
    assert fields[5].endswith("ms")
