"""An address whose certificate is not trusted is answered once, as a final outcome; in-process
only, MockTransport, no TLS, no network, invented names only."""

import inspect
import ssl
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import SPEC_FINAL_STATUS, TOKEN_HEADER, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
HTTPS = "https://ledger.example.test/base/"
REAL_PAGE = proxy._page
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
    address=HTTPS,
)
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
SPEC_CERT_LINE = (
    "spec unavailable for demo-ledger: the certificate of ledger.example.test is not trusted"
)
RELAY_CERT_LINE = (
    "upstream unreachable: demo-ledger: the certificate of ledger.example.test is not trusted"
)
SPEC_REFUSED_LINE = (
    "spec unavailable for demo-ledger: nothing answering on https://ledger.example.test/base/"
)


@pytest.fixture(autouse=True)
def _address_page(monkeypatch):
    """For a set holding an address entry the page renders only the token line; a
    Kubernetes-only set gets the real page."""
    real = proxy._page

    def page(token, services, *args, **kwargs):
        if any(s.address is not None for s in services):
            return f'<meta name="portdeck-token" content="{token}">'
        return real(token, services, *args, **kwargs)

    monkeypatch.setattr(proxy, "_page", page)


def _client(services, handler, settings=SETTINGS):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app(tuple(services), settings, transport=httpx.MockTransport(record))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, calls, token


def _verification_error() -> ssl.SSLCertVerificationError:
    return ssl.SSLCertVerificationError(
        1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate"
    )


def _chain(depth: int, root: ssl.SSLError, request: httpx.Request | None = None):
    """A raised httpx.ConnectError whose explicit cause chain reaches root through depth - 1
    stand-in layers (depth 2 is the pinned library's shape)."""
    try:
        try:
            raise root
        except ssl.SSLError as caught:
            current: BaseException = caught
            for _ in range(depth - 1):
                try:
                    raise Exception("stand-in for httpcore.ConnectError") from current  # noqa: TRY002
                except Exception as layer:  # noqa: BLE001
                    current = layer
            raise httpx.ConnectError("invented failure", request=request) from current
    except httpx.ConnectError as error:
        return error


def _cert_chain(depth: int, request: httpx.Request | None = None) -> httpx.ConnectError:
    return _chain(depth, _verification_error(), request)


def _raising(build):
    def handler(request: httpx.Request) -> httpx.Response:
        raise build(request)

    return handler


@pytest.mark.parametrize("depth", [1, 2, 5])
def test_classifier_finds_the_certificate_error_at_any_depth(depth):
    """Fails if a verification error deeper in the cause chain is missed."""
    error = _cert_chain(depth)
    layers, current = 0, error
    while current.__cause__ is not None:
        current, layers = current.__cause__, layers + 1
    assert layers == depth
    assert isinstance(current, ssl.SSLCertVerificationError)
    assert proxy._untrusted_certificate(error) is True


def test_classifier_follows_implicit_context():
    """Fails if only __cause__ is walked and an implicit __context__ is ignored."""
    try:
        try:
            raise _verification_error()
        except ssl.SSLError:
            raise httpx.ConnectError("invented failure")
    except httpx.ConnectError as caught:
        error = caught
    assert error.__cause__ is None
    assert isinstance(error.__context__, ssl.SSLCertVerificationError)
    assert proxy._untrusted_certificate(error) is True


def test_classifier_survives_a_cycle():
    """Fails if a cycle in the chain loops forever or is reported as a certificate error."""
    a = httpx.ConnectError("invented a")
    b = Exception("invented b")
    a.__cause__ = b
    b.__context__ = a
    assert proxy._untrusted_certificate(a) is False


def test_classifier_ignores_other_ssl_errors():
    """Fails if a plain ssl.SSLError (not a verification failure) counts as untrusted."""
    for depth in (1, 2, 5):
        error = _chain(depth, ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number"))
        assert proxy._untrusted_certificate(error) is False


@pytest.mark.parametrize("depth", [1, 2, 5])
def test_spec_answers_an_untrusted_certificate_once(depth):
    """Fails if the spec route retries, answers 502, or words the certificate line differently."""
    client, calls, token = _client((LEDGER,), _raising(lambda r: _cert_chain(depth, r)))
    response = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert response.status_code == proxy.CERT_UNTRUSTED_STATUS == SPEC_FINAL_STATUS
    assert response.text == SPEC_CERT_LINE
    assert "\n" not in response.text
    assert len(calls) == 1


@pytest.mark.parametrize("depth", [1, 2, 5])
def test_relay_answers_an_untrusted_certificate_once(depth):
    """Fails if the relay retries, answers 502, or words the certificate line differently."""
    client, calls, token = _client((LEDGER,), _raising(lambda r: _cert_chain(depth, r)))
    response = client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert response.status_code == proxy.CERT_UNTRUSTED_STATUS
    assert response.text == RELAY_CERT_LINE
    assert len(calls) == 1


def test_a_refused_connection_is_answered_as_before():
    """Fails if a connection failure without a verification error loses its 502 line."""
    refused = _raising(lambda r: httpx.ConnectError("connection refused", request=r))
    client, _, token = _client((LEDGER,), refused)
    spec = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert spec.status_code == 502
    assert spec.text == SPEC_REFUSED_LINE
    relay = client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert relay.status_code == 502
    assert relay.text == "upstream unreachable: demo-ledger"

    plain = _raising(lambda r: _chain(2, ssl.SSLError(1, "[SSL] invented protocol error"), r))
    client, _, token = _client((LEDGER,), plain)
    spec = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert spec.status_code == 502
    assert spec.text == SPEC_REFUSED_LINE


def test_the_page_treats_the_certificate_status_as_final():
    """Fails if the certificate status is the retried 502 or the page stops treating every
    other status as final."""
    assert proxy.CERT_UNTRUSTED_STATUS != 502
    page = REAL_PAGE("invented-token", (ORDERS,), "127.0.0.1:9123", end_leftovers=False)
    assert "response.status !== 502" in page


def test_verification_stays_on(monkeypatch):
    """Fails if any client portdeck builds passes verify, or httpx's default stops verifying."""
    assert inspect.signature(httpx.AsyncClient.__init__).parameters["verify"].default is True
    recorded = []

    class Recording(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            recorded.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(proxy.httpx, "AsyncClient", Recording)
    client, calls, token = _client(
        (LEDGER,), lambda request: httpx.Response(200, content=b'{"openapi": "3.0.0"}')
    )
    client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert len(calls) == 2
    assert len(recorded) >= 2
    assert all("verify" not in kwargs for kwargs in recorded)
    assert "verify=" not in inspect.getsource(proxy)
