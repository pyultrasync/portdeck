"""The spec fetch follows a redirect only on the service's own scheme, host and port, at most
SPEC_REDIRECTS_MAX times; the relay and the probe follow none.

In-process only, invented names only, every services file under tmp_path. Upstream answers come
from an httpx.MockTransport that records every request, so no host name is resolved.
"""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    PROBE_PATHS,
    REQUEST_HEADER,
    SPEC_FETCH_TIMEOUT,
    SPEC_FINAL_STATUS,
    SPEC_REDIRECT_SHOWN,
    SPEC_REDIRECTS_MAX,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
HOST = "http://ledger.example.test"
PORTED = "http://ledger.example.test:8081"
SECURE = "https://ledger.example.test"
HEADER = "x-demo-key"
VARIABLE = "DEMO_LEDGER_KEY"
VALUE = "invented-key-7f3a"
DOCUMENT = b'{"openapi": "3.1.0", "info": {"title": "invented"}, "paths": {}}'
UNAVAILABLE = "spec unavailable for {name}: upstream answered "
LEDGER = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "{base}/base"\n'
    'openapiPath = "/openapi.json"\n'
    f'defaultHeader = "{HEADER}"\n'
    f'defaultHeaderEnv = "{VARIABLE}"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
ORDERS = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


@pytest.fixture(autouse=True)
def header_value(monkeypatch):
    monkeypatch.setenv(VARIABLE, VALUE)


def _setup(tmp_path: Path, answer, base: str = HOST, text: str | None = None, **extra):
    """A client of the app over one services file, its request headers and the recorded calls."""
    path = tmp_path / "services.toml"
    path.write_text(LEDGER.replace("{base}", base) if text is None else text)
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return answer(request)

    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path),
        transport=httpx.MockTransport(record),
        **extra,
    )
    client = TestClient(
        app,
        base_url="http://127.0.0.1:9123",
        client=("127.0.0.1", 50000),
        follow_redirects=False,
    )
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, {TOKEN_HEADER: token, REQUEST_HEADER: "1"}, calls


def _moves(*locations: str, status: int = 302):
    """Redirects to each location in turn, then answers with the document."""
    left = list(locations)

    def answer(request: httpx.Request) -> httpx.Response:
        if left:
            return httpx.Response(status, headers={"location": left.pop(0)})
        return httpx.Response(200, content=DOCUMENT)

    return answer


def _urls(calls: list[httpx.Request]) -> list[str]:
    return [str(request.url) for request in calls]


def _unfollowed(status: int, target: str, why: str, name: str = "demo-ledger") -> str:
    start = UNAVAILABLE.format(name=name)
    return f"{start}{status}; the redirect to {target} is not followed: {why}"


def _assert_refused(response: httpx.Response, text: str) -> None:
    assert response.status_code == SPEC_FINAL_STATUS == 422
    assert response.text == text
    assert len(response.text.splitlines()) == 1


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    ("base", "location", "second"),
    [
        (PORTED, f"{PORTED}/base/openapi.json/", f"{PORTED}/base/openapi.json/"),
        (HOST, "v2/openapi.json?full=1", f"{HOST}/base/v2/openapi.json?full=1"),
        (HOST, "//ledger.example.test/v2", f"{HOST}/v2"),
        (HOST, "http://LEDGER.EXAMPLE.TEST:80/v2", f"{HOST}/v2"),
        (f"{HOST}:80", f"{HOST}/v2", f"{HOST}/v2"),
        (SECURE, f"{SECURE}:443/v2", f"{SECURE}/v2"),
    ],
    ids=["slash", "relative", "scheme-relative", "upper-case-80", "base-80", "https-443"],
)
def test_a_same_origin_redirect_is_followed(tmp_path, status, base, location, second):
    """Fails if a redirect on the service's own origin is refused or asked at another URL."""
    client, headers, calls = _setup(tmp_path, _moves(location, status=status), base)
    assert client.get("/spec/demo-ledger", headers=headers).status_code == 200
    first = f"{base.removesuffix(':80')}/base/openapi.json"
    assert _urls(calls) == [first, second]
    assert [request.method for request in calls] == ["GET", "GET"]


def test_each_hop_carries_the_header_and_timeout_and_no_cookie(tmp_path):
    """Fails if a hop loses the default header or the timeout, or sends a service-set cookie."""
    follow = _moves("/one", "/two", "/three")

    def answer(request: httpx.Request) -> httpx.Response:
        response = follow(request)
        response.headers["set-cookie"] = "demo-session=invented; Path=/"
        return response

    client, headers, calls = _setup(tmp_path, answer)
    assert client.get("/spec/demo-ledger", headers=headers).status_code == 200
    paths = ["/base/openapi.json", "/one", "/two", "/three"]
    assert _urls(calls) == [HOST + path for path in paths]
    waits = dict.fromkeys(("connect", "read", "write", "pool"), SPEC_FETCH_TIMEOUT)
    for request in calls:
        assert request.headers.get_list(HEADER) == [VALUE]
        assert request.extensions["timeout"] == waits
        assert "cookie" not in request.headers


@pytest.mark.parametrize(
    ("base", "location", "shown"),
    [
        (HOST, "http://elsewhere.example.test/v2", "http://elsewhere.example.test/v2"),
        (HOST, "//elsewhere.example.test/v2", "http://elsewhere.example.test/v2"),
        (PORTED, "http://ledger.example.test:8082/v2", "http://ledger.example.test:8082/v2"),
        (HOST, f"{SECURE}/v2", f"{SECURE}/v2"),
        (SECURE, f"{HOST}/v2", f"{HOST}/v2"),
        (
            HOST,
            "http://ann:pw@elsewhere.example.test/a%0Ab?key=s#f",
            "http://elsewhere.example.test/a%0Ab",
        ),
    ],
    ids=["host", "scheme-relative", "port", "to-https", "to-http", "credentials-and-query"],
)
def test_a_redirect_off_the_origin_is_refused(tmp_path, base, location, shown):
    """Fails if an off-origin target is asked, or its line is not the exact credential-free one."""
    client, headers, calls = _setup(tmp_path, _moves(location), base)
    response = client.get("/spec/demo-ledger", headers=headers)
    _assert_refused(response, _unfollowed(302, shown, f"it leaves {base}"))
    assert _urls(calls) == [f"{base}/base/openapi.json"]


def test_a_second_hop_off_the_origin_is_refused(tmp_path):
    """Fails if only the first redirect is checked against the service's origin."""
    away = "http://elsewhere.example.test/v2"
    client, headers, calls = _setup(tmp_path, _moves("/v2", away))
    response = client.get("/spec/demo-ledger", headers=headers)
    _assert_refused(response, _unfollowed(302, away, f"it leaves {HOST}"))
    assert _urls(calls) == [f"{HOST}/base/openapi.json", f"{HOST}/v2"]


def test_a_same_origin_target_with_credentials_is_refused(tmp_path):
    """Fails if a target carrying a user name and password is asked or its password is shown."""
    location = "http://ann:invented-pw@ledger.example.test/v2"
    client, headers, calls = _setup(tmp_path, _moves(location))
    response = client.get("/spec/demo-ledger", headers=headers)
    why = "it carries a user name or password"
    _assert_refused(response, _unfollowed(302, f"{HOST}/v2", why))
    assert "invented-pw" not in response.text
    assert len(calls) == 1


def test_a_redirect_loop_stops_at_the_limit(tmp_path):
    """Fails if the limit is not 3 or a document that redirects to itself is asked past it."""
    assert SPEC_REDIRECTS_MAX == 3
    own = f"{HOST}/base/openapi.json"
    client, headers, calls = _setup(
        tmp_path, lambda request: httpx.Response(302, headers={"location": own})
    )
    response = client.get("/spec/demo-ledger", headers=headers)
    _assert_refused(response, _unfollowed(302, own, "3 redirects were already followed"))
    assert _urls(calls) == [own] * 4


@pytest.mark.parametrize(
    ("status", "location", "reason"),
    [
        (302, None, "302 with no redirect to follow"),
        (300, "/v2", "300 with no redirect to follow"),
        (302, "mailto:ann", "a redirect whose Location is not an address"),
    ],
    ids=["no-location", "300", "mailto"],
)
def test_a_redirect_with_nowhere_to_go_is_refused(tmp_path, status, location, reason):
    """Fails if a 3xx with no usable target is followed, retried or answered by another line."""
    sent = {} if location is None else {"location": location}
    client, headers, calls = _setup(
        tmp_path, lambda request: httpx.Response(status, headers=sent)
    )
    response = client.get("/spec/demo-ledger", headers=headers)
    _assert_refused(response, UNAVAILABLE.format(name="demo-ledger") + reason)
    assert len(calls) == 1


def test_a_long_target_is_cut(tmp_path):
    """Fails if a refused target is shown past SPEC_REDIRECT_SHOWN characters."""
    away = "http://elsewhere.example.test/" + "a" * 5000
    client, headers, calls = _setup(tmp_path, _moves(away))
    response = client.get("/spec/demo-ledger", headers=headers)
    shown = away[:SPEC_REDIRECT_SHOWN]
    _assert_refused(response, _unfollowed(302, shown, f"it leaves {HOST}"))
    assert len(calls) == 1


def test_a_redirect_to_the_in_cluster_host_is_refused(tmp_path):
    """Fails if a forwarded service's redirect to its in-cluster host is asked or not named."""
    inside = "http://demo-orders.demo.svc:8080/openapi.json/"
    client, headers, calls = _setup(tmp_path, _moves(inside), text=ORDERS)
    response = client.get("/spec/demo-orders", headers=headers)
    why = "it leaves http://127.0.0.1:18080"
    _assert_refused(response, _unfollowed(302, inside, why, name="demo-orders"))
    assert _urls(calls) == ["http://127.0.0.1:18080/openapi.json"]


def test_the_relay_hands_a_same_origin_redirect_back(tmp_path):
    """Fails if the relay follows a same-origin redirect or changes its Location."""
    client, headers, calls = _setup(tmp_path, _moves("/v2"))
    response = client.get("/proxy/demo-ledger/items", headers=headers)
    assert (response.status_code, response.headers["location"]) == (302, "/v2")
    assert _urls(calls) == [f"{HOST}/base/items"]


def test_the_probe_follows_no_same_origin_redirect(tmp_path):
    """Fails if the probe asks a redirect's target or reports a document behind one."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2":
            return httpx.Response(200, content=DOCUMENT)
        return httpx.Response(302, headers={"location": "/v2"})

    client, headers, calls = _setup(tmp_path, answer, spec_probe=True)
    response = client.post("/probe/demo-ledger", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"state": "no-document"}
    assert sorted(_urls(calls)) == sorted(f"{HOST}/base{path}" for path in PROBE_PATHS)


@pytest.mark.parametrize("name", ["README.md", "docs/SETUP.md"])
def test_the_documents_state_the_limit_the_code_uses(name):
    """Fails if a document's redirect rule or limit differs from the code's."""
    flat = " ".join((ROOT / name).read_text().split())
    assert f"same scheme, host and port, at most {SPEC_REDIRECTS_MAX} times" in flat


def test_the_design_states_both_constants_with_their_values():
    """Fails if DESIGN.md states another value for either redirect constant."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert f"`SPEC_REDIRECTS_MAX` ({SPEC_REDIRECTS_MAX})" in flat
    assert f"`SPEC_REDIRECT_SHOWN` ({SPEC_REDIRECT_SHOWN})" in flat
