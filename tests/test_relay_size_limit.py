"""The relay refuses a service's answer larger than RELAY_MAX_BYTES, counted after decoding."""

import gzip
import tracemalloc
import zlib
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
ORDERS = Service(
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
LEDGER = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
    address="http://ledger.example:8080",
)
MIB = 1024 * 1024
DESIGN = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
PLAIN = b"".join(b"order %d is packed\n" % number for number in range(200))


class Counting(httpx.AsyncByteStream):
    """Yields the given pieces, then raises the given error if any; counts the bytes yielded."""

    def __init__(self, pieces, error=None):
        self.pieces = pieces
        self.error = error
        self.yielded = 0
        self.closed = False

    async def __aiter__(self):
        for piece in self.pieces:
            self.yielded += len(piece)
            yield piece
        if self.error is not None:
            raise self.error

    async def aclose(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _address_page(monkeypatch):
    """The page does not list an address entry, so a set holding one gets only the token line."""
    real = proxy._page

    def page(token, services, *args, **kwargs):
        if any(s.address is not None for s in services):
            return f'<meta name="portdeck-token" content="{token}">'
        return real(token, services, *args, **kwargs)

    monkeypatch.setattr(proxy, "_page", page)


def _setup(handler, service=ORDERS):
    app = build_app((service,), SETTINGS, transport=httpx.MockTransport(handler))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, token


def _get(client, token, service=ORDERS):
    return client.get(f"/proxy/{service.name}/x", headers={proxy.TOKEN_HEADER: token})


def _call(handler, service=ORDERS):
    client, token = _setup(handler, service)
    return _get(client, token, service)


def _raw_deflate(data: bytes) -> bytes:
    packer = zlib.compressobj(wbits=-15)
    return packer.compress(data) + packer.flush()


def test_the_limit_and_its_refusal_line_are_fixed():
    """Fails if the limit is not 50 MiB or its refusal is not one line naming the service."""
    assert proxy.RELAY_MAX_BYTES == 50 * 1024 * 1024
    assert "{name}" in proxy.RELAY_TOO_LARGE
    assert "50 MiB" in proxy.RELAY_TOO_LARGE
    assert "\n" not in proxy.RELAY_TOO_LARGE


def test_an_answer_at_the_shipped_limit_is_passed_on_whole():
    """Fails if an answer of exactly the shipped limit is refused, cut or loses its headers."""
    body = b"x" * proxy.RELAY_MAX_BYTES
    response = _call(lambda request: httpx.Response(201, headers={"x-up": "yes"}, content=body))
    assert response.status_code == 201
    assert response.headers["x-up"] == "yes"
    assert "x-portdeck-refused" not in response.headers
    same = response.content == body
    assert same, "the body arrived changed"


@pytest.mark.parametrize("service", [ORDERS, LEDGER], ids=lambda service: service.name)
def test_an_answer_one_byte_over_the_limit_is_refused(monkeypatch, service):
    """Fails if one byte over the limit is not refused with one marked line and nothing else."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", 16)
    response = _call(
        lambda request: httpx.Response(200, headers={"x-up": "yes"}, content=b"x" * 17), service
    )
    assert response.status_code == 502
    assert response.text == proxy.RELAY_TOO_LARGE.format(name=service.name)
    assert response.headers["x-portdeck-refused"] == "1"
    assert "x-up" not in response.headers


@pytest.mark.parametrize("headers", [{}, {"content-length": "1"}])
def test_an_oversized_answer_is_not_read_further(monkeypatch, headers):
    """Fails if the relay reads on past the limit, trusts Content-Length or stays connected."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", 16)
    stream = Counting([b"x" * 8] * 64)
    response = _call(lambda request: httpx.Response(200, headers=headers, stream=stream))
    assert response.status_code == 502
    assert stream.yielded == 24
    assert stream.closed


@pytest.mark.parametrize("streamed", [False, True], ids=["content", "stream"])
@pytest.mark.parametrize(
    ("coding", "sent"),
    [
        pytest.param("gzip", gzip.compress(PLAIN), id="gzip"),
        pytest.param("deflate", zlib.compress(PLAIN), id="deflate-zlib"),
        pytest.param("deflate", _raw_deflate(PLAIN), id="deflate-raw"),
        pytest.param("gzip, gzip", gzip.compress(gzip.compress(PLAIN)), id="gzip-gzip"),
        pytest.param("deflate, gzip", gzip.compress(zlib.compress(PLAIN)), id="deflate-gzip"),
        pytest.param("br", PLAIN, id="br-undecoded"),
    ],
)
def test_a_coded_answer_within_the_limit_arrives_decoded(monkeypatch, coding, sent, streamed):
    """Fails if a coded answer within the limit does not arrive as its original bytes."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", len(PLAIN))
    pieces = [sent[at : at + 100] for at in range(0, len(sent), 100)]
    body = {"stream": Counting(pieces)} if streamed else {"content": sent}
    response = _call(
        lambda request: httpx.Response(200, headers={"content-encoding": coding}, **body)
    )
    assert response.status_code == 200
    assert response.content == PLAIN


@pytest.mark.parametrize("coding", ["gzip", "gzip, gzip"])
def test_a_small_answer_that_decodes_to_a_huge_one_stays_small_in_memory(monkeypatch, coding):
    """Fails if a highly compressed answer is decoded far past the limit before it is refused."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", MIB)
    sent = bytes(32 * MIB)
    for _ in coding.split(","):
        sent = gzip.compress(sent)
    stream = Counting([sent])
    client, token = _setup(
        lambda request: httpx.Response(200, headers={"content-encoding": coding}, stream=stream)
    )
    tracemalloc.start()
    try:
        response = _get(client, token)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert response.status_code == 502
    assert response.text == proxy.RELAY_TOO_LARGE.format(name="demo-orders")
    assert peak < 16 * MIB


def test_an_over_limit_call_is_kept_as_one_with_no_answer(monkeypatch):
    """Fails if an over-limit call is not kept once in the history as unanswered with 502."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", 16)
    client, token = _setup(lambda request: httpx.Response(200, content=b"x" * 17))
    _get(client, token)
    calls = client.app.state.call_history.calls("demo-orders")
    assert [(call.status, call.answered) for call in calls] == [(502, False)]


def test_an_answer_that_breaks_off_is_unreachable(monkeypatch):
    """Fails if a read error in the middle of an answer is not the unreachable refusal."""
    monkeypatch.setattr(proxy, "RELAY_MAX_BYTES", 16)
    stream = Counting([b"x" * 8], error=httpx.ReadError("broken off"))
    response = _call(lambda request: httpx.Response(200, stream=stream))
    assert response.status_code == 502
    assert response.text == "upstream unreachable: demo-orders"
    assert stream.yielded == 8


def test_the_design_states_the_limit():
    """Fails if DESIGN.md stops stating the relay limit or its refusal line."""
    design = " ".join(DESIGN.read_text(encoding="utf-8").split())
    assert "`RELAY_MAX_BYTES` (50 MiB, 52428800 bytes)" in design
    assert proxy.RELAY_TOO_LARGE.format(name="<name>") in design
    assert str(proxy.RELAY_MAX_BYTES) in design
