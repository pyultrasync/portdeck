"""One default request header per service, its value read from the environment at send time.

In-process only, invented names only, every file under tmp_path. Upstream answers come from an
httpx.MockTransport that records every request; kubectl and ports are reached only through the
fakes in tests/conftest.py.
"""

import logging
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    EDIT_APPLY_PATH,
    EDIT_PREVIEW_PATH,
    REMOVE_PREVIEW_PATH,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import RegistryError, load_registry
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
FIXED_TOKEN = "invented-live-token-" + "0" * 23
BASE_URL = "http://127.0.0.1:9123"
CLIENT = ("127.0.0.1", 50000)
GET_HEADERS = {TOKEN_HEADER: FIXED_TOKEN}
POST_HEADERS = {TOKEN_HEADER: FIXED_TOKEN, REQUEST_HEADER: "1"}
HEADER = "X-Demo-Auth"
VARIABLE = "DEMO_ORDERS_AUTH"
VALUE = "Bearer invented-one"
SENTINEL = "invented-sentinel-7f3a"
KEYS = f'defaultHeader = "{HEADER}"\ndefaultHeaderEnv = "{VARIABLE}"\n'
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
    "readOnly = false\n"
)
LEDGER = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "http://ledger.example.test:8081/base"\n'
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
DOCUMENT = b'{"openapi": "3.1.0", "info": {"title": "invented"}, "paths": {}}'
RELAY = "/proxy/demo-orders/items"
SPEC = "/spec/demo-orders"
both_routes = pytest.mark.parametrize("route", [RELAY, SPEC], ids=["relay", "spec"])


@pytest.fixture(autouse=True)
def fixed_start(monkeypatch):
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    monkeypatch.delenv(VARIABLE, raising=False)


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(text)
    return path


def _document(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=DOCUMENT)


def _app(tmp_path: Path, text: str = ORDERS + KEYS, answer=_document, **extra):
    """The recorded upstream requests and a client of the app over one services file."""
    path = _write(tmp_path, text)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path),
        transport=httpx.MockTransport(handler),
        services_file=path,
        **extra,
    )
    return seen, TestClient(app, base_url=BASE_URL, client=CLIENT, follow_redirects=False)


def _sent(request: httpx.Request, header: str = HEADER) -> list[str]:
    """Every value the request carries for the header, matched in any letter case."""
    pairs = request.headers.multi_items()
    return [value for key, value in pairs if key.lower() == header.lower()]


def _one_line(text: str) -> bool:
    return len(text.splitlines()) == 1


# 1. Loading


@pytest.mark.parametrize("entry", [ORDERS, LEDGER], ids=["kubernetes", "address"])
def test_an_entry_with_both_keys_loads(tmp_path, entry):
    """Fails if either kind of entry refuses the two keys or holds other than the two names."""
    (service,) = load_registry(_write(tmp_path, entry + KEYS))
    assert (service.default_header, service.default_header_env) == (HEADER, VARIABLE)


@pytest.mark.parametrize("entry", [ORDERS, LEDGER], ids=["kubernetes", "address"])
def test_an_entry_with_neither_key_sends_the_same_headers(tmp_path, monkeypatch, entry):
    """Fails if an entry without the keys holds a default header or sends any other header."""
    (service,) = load_registry(_write(tmp_path, entry))
    assert (service.default_header, service.default_header_env) == (None, None)
    monkeypatch.setenv(VARIABLE, VALUE)
    seen, client = _app(tmp_path, entry)
    typed = {**GET_HEADERS, "X-Typed": "1"}
    assert client.get(f"/proxy/{service.name}/items", headers=typed).status_code == 200
    assert client.get(f"/spec/{service.name}", headers=GET_HEADERS).status_code == 200
    usual = {"host", "accept", "accept-encoding", "user-agent"}
    assert set(seen[0].headers) == usual | {"x-typed"}
    assert set(seen[1].headers) == usual | {"connection"}


# 2. Refusals when the file loads


def _pair(header: str, variable: str) -> str:
    return f"defaultHeader = {header}\ndefaultHeaderEnv = {variable}\n"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (f'defaultHeader = "{HEADER}"\n', "defaultHeaderEnv is missing"),
        (f'defaultHeaderEnv = "{VARIABLE}"\n', "defaultHeader is missing"),
        (_pair('""', '"DEMO"'), "valid HTTP header name"),
        (_pair('"X Demo"', '"DEMO"'), "valid HTTP header name"),
        (_pair('"X-Demo:"', '"DEMO"'), "valid HTTP header name"),
        (_pair("7", '"DEMO"'), "valid HTTP header name"),
        (_pair('"Host"', '"DEMO"'), "a header portdeck never sends"),
        (_pair('"Cookie"', '"DEMO"'), "a header portdeck never sends"),
        (_pair('"X-Portdeck-Token"', '"DEMO"'), "a header portdeck never sends"),
        (_pair('"Sec-Demo"', '"DEMO"'), "a header portdeck never sends"),
        (_pair('"X-Demo"', '""'), "must be an environment variable name"),
        (_pair('"X-Demo"', '"7DEMO"'), "must be an environment variable name"),
        (_pair('"X-Demo"', '"DEMO AUTH"'), "must be an environment variable name"),
        (_pair('"X-Demo"', "7"), "must be an environment variable name"),
    ],
    ids=[
        "only-header", "only-variable", "header-empty", "header-space", "header-colon",
        "header-number", "host", "cookie", "portdeck-token", "sec-prefix", "variable-empty",
        "variable-digit", "variable-space", "variable-number",
    ],
)
def test_an_invalid_pair_is_refused_in_one_line(tmp_path, lines, expected):
    """Fails if a half-set or invalid pair loads, or its refusal is not one line naming why."""
    with pytest.raises(RegistryError) as caught:
        load_registry(_write(tmp_path, ORDERS + lines))
    message = str(caught.value)
    assert message.startswith("service demo-orders: ")
    assert expected in message
    assert _one_line(message)


def test_a_credential_in_the_variable_key_is_not_repeated(tmp_path):
    """Fails if a credential pasted in place of the variable name shows in the refusal."""
    with pytest.raises(RegistryError) as caught:
        load_registry(_write(tmp_path, ORDERS + _pair('"X-Demo"', f'"Bearer {SENTINEL}"')))
    leaked = SENTINEL in str(caught.value)
    assert not leaked


# 3 to 5. Sending


@both_routes
@pytest.mark.parametrize("entry", [ORDERS, LEDGER], ids=["kubernetes", "address"])
def test_the_header_is_sent_with_the_variables_value(tmp_path, monkeypatch, route, entry):
    """Fails if the relay or the spec fetch does not send the header once with the value."""
    monkeypatch.setenv(VARIABLE, VALUE)
    seen, client = _app(tmp_path, entry + KEYS)
    if entry is LEDGER:
        route = route.replace("demo-orders", "demo-ledger")
    assert client.get(route, headers=GET_HEADERS).status_code == 200
    assert [_sent(r) for r in seen] == [[VALUE]]


@both_routes
def test_a_changed_variable_changes_the_next_value(tmp_path, monkeypatch, route):
    """Fails if the value is held from an earlier call or from the app's start."""
    seen, client = _app(tmp_path)
    for value in (VALUE, "Bearer invented-two"):
        monkeypatch.setenv(VARIABLE, value)
        assert client.get(route, headers=GET_HEADERS).status_code == 200
    assert [_sent(r) for r in seen] == [[VALUE], ["Bearer invented-two"]]


# 6 and 9. A value that cannot be sent


@both_routes
@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_an_unset_variable_is_refused_until_it_is_set(tmp_path, monkeypatch, route, value):
    """Fails if a call goes out without the value, the answer is not one 422 line naming the
    variable, or the next call after setting it does not succeed."""
    if value is not None:
        monkeypatch.setenv(VARIABLE, value)
    seen, client = _app(tmp_path)
    answer = client.get(route, headers=GET_HEADERS)
    assert answer.status_code == 422
    assert VARIABLE in answer.text
    assert _one_line(answer.text)
    assert seen == []
    monkeypatch.setenv(VARIABLE, VALUE)
    assert client.get(route, headers=GET_HEADERS).status_code == 200
    assert [_sent(r) for r in seen] == [[VALUE]]


@both_routes
@pytest.mark.parametrize(
    "value",
    [f"{SENTINEL}\nX-More: 1", f" {SENTINEL}", f"{SENTINEL}é", f"{SENTINEL}\x7f"],
    ids=["newline", "leading-space", "non-ascii", "del"],
)
def test_an_illegal_value_is_refused_unseen(tmp_path, monkeypatch, route, value):
    """Fails if an illegal value is sent, repaired or repeated in the answer."""
    monkeypatch.setenv(VARIABLE, value)
    seen, client = _app(tmp_path)
    answer = client.get(route, headers=GET_HEADERS)
    leaked = SENTINEL in answer.text
    assert not leaked
    assert answer.status_code == 422
    assert VARIABLE in answer.text
    assert _one_line(answer.text)
    assert len(seen) == 0


# 7 and 8. The same header typed in the form


@pytest.mark.parametrize("variable_set", [True, False], ids=["set", "unset"])
def test_a_typed_header_wins_in_any_letter_case(tmp_path, monkeypatch, variable_set):
    """Fails if the default replaces or joins a typed header, or a typed one needs the variable."""
    if variable_set:
        monkeypatch.setenv(VARIABLE, VALUE)
    seen, client = _app(tmp_path)
    typed = {**GET_HEADERS, HEADER.upper(): "typed-value"}
    assert client.get(RELAY, headers=typed).status_code == 200
    assert [_sent(r) for r in seen] == [["typed-value"]]


@pytest.mark.parametrize("blank", ["", "  ", "Bearer", "Bearer ", "bearer"])
def test_an_unfilled_typed_header_gets_the_default(tmp_path, monkeypatch, blank):
    """Fails if a blank value or a bare Bearer beats the default or is sent beside it."""
    monkeypatch.setenv(VARIABLE, VALUE)
    seen, client = _app(tmp_path)
    typed = {**GET_HEADERS, HEADER.lower(): blank}
    assert client.get(RELAY, headers=typed).status_code == 200
    assert [_sent(r) for r in seen] == [[VALUE]]


# 10. The value stays out of sight


def test_the_value_shows_nowhere(tmp_path, monkeypatch, capsys, caplog):
    """Fails if the value shows in a page, status, settings, answer, command output, request
    line, log record or the services file after a success, a failed connection or a refusal."""
    caplog.set_level(logging.DEBUG)
    lines: list[str] = []
    failing: list[bool] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if failing:
            raise httpx.ConnectError(f"invented failure {_sent(request)}", request=request)
        return _document(request)

    seen, client = _app(tmp_path, answer=answer, request_log=lines.append)
    shown: dict[str, str] = {}

    def collect(step: str, status: int) -> None:
        for route in (RELAY, SPEC):
            reply = client.get(route, headers=GET_HEADERS)
            assert reply.status_code == status
            shown[f"{step} {route}"] = f"{reply.text}\n{reply.headers.multi_items()}"
        for route in ("/", "/status", "/services/demo-orders/settings"):
            reply = client.get(route, headers=GET_HEADERS if route != "/" else {})
            assert reply.status_code == 200
            shown[f"{step} {route}"] = f"{reply.text}\n{reply.headers.multi_items()}"

    monkeypatch.setenv(VARIABLE, f"Bearer {SENTINEL}")
    collect("success", 200)
    failing.append(True)
    collect("connect-error", 502)
    delivered = [_sent(r) == [f"Bearer {SENTINEL}"] for r in seen]
    assert delivered == [True] * 4
    monkeypatch.setenv(VARIABLE, f"{SENTINEL}\nX-More: 1")
    collect("illegal", 422)
    assert len(seen) == 4

    path = tmp_path / "services.toml"
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 0
    printed = capsys.readouterr()
    assert "demo-orders" in printed.out
    assert any(RELAY in line for line in lines)
    shown["command output"] = printed.out + printed.err
    shown["request log"] = "\n".join(lines)
    shown["log records"] = caplog.text + repr([(r.msg, r.args) for r in caplog.records])
    shown["services file"] = path.read_bytes().decode()
    leaks = [place for place, text in shown.items() if SENTINEL in text]
    assert leaks == []


# 11 and 12. The page's edit, remove and add


def test_an_edit_keeps_both_lines_and_the_header(tmp_path, monkeypatch):
    """Fails if an applied edit changes either line's bytes or the next relay loses the header,
    or if such an entry cannot be previewed for removal."""
    monkeypatch.setenv(VARIABLE, VALUE)
    kept = f'defaultHeader   = "{HEADER}"  # kept\ndefaultHeaderEnv = \'{VARIABLE}\'\n'
    seen, client = _app(tmp_path, ORDERS + kept + "\n" + LEDGER)
    body = {"name": "demo-orders", "values": {"environment": "staging"}}
    preview = client.post(EDIT_PREVIEW_PATH, headers=POST_HEADERS, json=body)
    assert preview.status_code == 200
    body["proof"] = preview.json()["proof"]
    assert client.post(EDIT_APPLY_PATH, headers=POST_HEADERS, json=body).status_code == 200
    expected = ORDERS.replace('"dev"', '"staging"') + kept + "\n" + LEDGER
    assert (tmp_path / "services.toml").read_bytes() == expected.encode()
    assert client.get(RELAY, headers=GET_HEADERS).status_code == 200
    assert [_sent(r) for r in seen] == [[VALUE]]
    cut = client.post(REMOVE_PREVIEW_PATH, headers=POST_HEADERS, json={"name": "demo-orders"})
    assert cut.status_code == 200
    assert kept in cut.json()["entry"]


def test_the_page_add_refuses_the_two_keys(tmp_path):
    """Fails if the add preview accepts the keys, drops them silently or changes the file."""
    _, client = _app(tmp_path)
    before = (tmp_path / "services.toml").read_bytes()
    entry = {
        "name": "demo-new", "context": "demo-cluster", "namespace": "demo",
        "target": "svc/demo-new", "remotePort": 8080, "localPort": 18090,
        "openapiPath": "/openapi.json", "environment": "dev",
    }
    accepted = client.post("/services/preview", headers=POST_HEADERS, json={"entry": entry})
    assert accepted.status_code == 200
    entry |= {"defaultHeader": HEADER, "defaultHeaderEnv": VARIABLE}
    refused = client.post("/services/preview", headers=POST_HEADERS, json={"entry": entry})
    assert refused.status_code == 422
    assert _one_line(refused.text)
    assert (tmp_path / "services.toml").read_bytes() == before


# 13 and 14. Where the header never goes


@both_routes
def test_a_redirect_is_not_followed_with_the_header(tmp_path, monkeypatch, route):
    """Fails if a redirect to another host causes a second request."""
    monkeypatch.setenv(VARIABLE, VALUE)
    elsewhere = {"location": "http://elsewhere.example.test/items"}
    seen, client = _app(tmp_path, LEDGER + KEYS, lambda _: httpx.Response(302, headers=elsewhere))
    client.get(route.replace("demo-orders", "demo-ledger"), headers=GET_HEADERS)
    assert [r.url.host for r in seen] == ["ledger.example.test"]
    assert _sent(seen[0]) == [VALUE]


def test_a_local_document_needs_no_variable(tmp_path):
    """Fails if a document read from a local file asks for the variable or the upstream."""
    (tmp_path / "invented.json").write_bytes(DOCUMENT)
    text = ORDERS.replace('openapiPath = "/openapi.json"', 'openapiFile = "invented.json"')
    seen, client = _app(tmp_path, text + KEYS)
    answer = client.get(SPEC, headers=GET_HEADERS)
    assert answer.status_code == 200
    assert answer.json()["openapi"] == "3.1.0"
    assert seen == []


def test_a_probe_never_carries_the_header(tmp_path, monkeypatch):
    """Fails if a probe sends the default header."""
    monkeypatch.setenv(VARIABLE, VALUE)
    seen, client = _app(tmp_path, spec_probe=True)
    assert client.post("/probe/demo-orders", headers=POST_HEADERS).status_code == 200
    assert seen
    assert all(_sent(r) == [] for r in seen)


@both_routes
def test_the_token_check_comes_before_the_variable(tmp_path, route):
    """Fails if a call without the token learns that the variable is unset."""
    seen, client = _app(tmp_path)
    answer = client.get(route)
    assert answer.status_code == 403
    assert VARIABLE not in answer.text
    assert seen == []


# 15. The documents


def test_setup_names_both_keys():
    """Fails if SETUP.md omits a key or where the variable is set."""
    setup = " ".join((ROOT / "docs/SETUP.md").read_text(encoding="utf-8").split())
    assert "- `defaultHeader`: optional" in setup
    assert "- `defaultHeaderEnv`: the name" in setup
    assert "The services file holds only the two names, never the value." in setup
    assert (
        "The variable must be set in the environment portdeck runs in, before it starts; "
        "the settings file does not supply it."
    ) in setup
