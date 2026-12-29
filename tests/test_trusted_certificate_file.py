"""One trusted certificate file per https address service, on the relay, spec fetch and probe.

In-process only, invented names only, every file under tmp_path. Upstream answers come from an
httpx.MockTransport, so no socket and no TLS connection is opened.
"""

import ssl
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import (
    ADDRESS_CHECK_PATH,
    CATALOG_RUNNING,
    EDIT_APPLY_PATH,
    EDIT_PREVIEW_PATH,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import RegistryError, load_registry
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
FIXED_TOKEN = "invented-live-token-" + "0" * 23
HEADERS = {TOKEN_HEADER: FIXED_TOKEN, REQUEST_HEADER: "1"}
KEY = "trustedCertificateFile"
KEY_LINE = f'{KEY} = "demo-ca.pem"\n'
# An invented authority's public certificate; its private key was never kept.
CERTIFICATE = """\
-----BEGIN CERTIFICATE-----
MIIBqjCCAVGgAwIBAgIUIre/0rTuTeXeG5t2TfRKJfjCjs8wCgYIKoZIzj0EAwIw
IjEgMB4GA1UEAwwXSW52ZW50ZWQgRGVtbyBBdXRob3JpdHkwIBcNMjYxMjI0MDY0
ODQ5WhgPMjEyNjExMzAwNjQ4NDlaMCIxIDAeBgNVBAMMF0ludmVudGVkIERlbW8g
QXV0aG9yaXR5MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEiccvzpowqufuKAXi
Pxk8XXgpzVjlJtu12sR43OQPxTU6EL9cnPOVA21yle9RGh5ytz02Utz0aZWaWVgR
Q6jvE6NjMGEwHQYDVR0OBBYEFNTs1R88shG4XDkvNKkHHDR2Yy5DMB8GA1UdIwQY
MBaAFNTs1R88shG4XDkvNKkHHDR2Yy5DMA8GA1UdEwEB/wQFMAMBAf8wDgYDVR0P
AQH/BAQDAgIEMAoGCCqGSM49BAMCA0cAMEQCIGZq28maa8dQKN5VDY9Tq9zov10N
lCGUgSJWj3ppmR2rAiAI1TcWUnP/83rZ4c+vRViy1cT2nSvlVX1qIjxt4OTDLw==
-----END CERTIFICATE-----
"""
LEDGER_ADDRESS = "https://ledger.example.test/base"
COMMON = 'openapiPath = "/openapi.json"\nenvironment = "dev"\nreadOnly = false\n'
LEDGER = f'[[services]]\nname = "demo-ledger"\naddress = "{LEDGER_ADDRESS}"\n' + COMMON
PLAIN = '[[services]]\nname = "demo-plain"\naddress = "https://plain.example.test"\n' + COMMON
ORDERS = (
    '[[services]]\nname = "demo-orders"\ncontext = "demo-cluster"\nnamespace = "demo"\n'
    'target = "svc/demo-orders"\nremotePort = 8080\nlocalPort = 18080\n'
) + COMMON
ALL = LEDGER + KEY_LINE + PLAIN + ORDERS
CALLS = {
    "relay": ("GET", "/proxy/{}/items"),
    "spec": ("GET", "/spec/{}"),
    "probe": ("POST", "/probe/{}"),
}
every_connection = pytest.mark.parametrize("kind", list(CALLS))


@pytest.fixture(autouse=True)
def fixed_start(monkeypatch):
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)


@pytest.fixture
def built(monkeypatch):
    """The keyword arguments of every upstream client built, in order."""
    recorded: list[dict] = []

    class Recording(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            recorded.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(proxy.httpx, "AsyncClient", Recording)
    return recorded


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(text)
    return path


def _document(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b'{"openapi": "3.1.0", "info": {}, "paths": {}}')


def _app(tmp_path: Path, answer=_document, **extra):
    """The recorded upstream requests and a client of the app over one services file."""
    path = _write(tmp_path, ALL)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path),
        transport=httpx.MockTransport(handler),
        services_file=path,
        spec_probe=True,
        **extra,
    )
    client = TestClient(
        app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000), follow_redirects=False
    )
    return seen, client


def _call(client: TestClient, kind: str, name: str = "demo-ledger") -> httpx.Response:
    method, route = CALLS[kind]
    return client.request(method, route.format(name), headers=HEADERS)


def _one_line(text: str) -> bool:
    return len(text.splitlines()) == 1


def test_the_path_loads_and_an_entry_without_it_is_unchanged(tmp_path):
    """Fails if the loader opens the file, resolves the path elsewhere, or gives another entry
    a path."""
    ledger, plain, orders = load_registry(_write(tmp_path, ALL))
    assert not (tmp_path / "demo-ca.pem").exists()
    assert ledger.trusted_certificate_file == tmp_path / "demo-ca.pem"
    assert plain.trusted_certificate_file is None
    assert orders.trusted_certificate_file is None


@pytest.mark.parametrize(
    ("entry", "value", "expected"),
    [
        (LEDGER, '""', "must be a non-empty string"),
        (LEDGER, "7", "must be a non-empty string"),
        (LEDGER, '"demo\\nca.pem"', "must not contain control characters"),
        (LEDGER, '"~invented-unknown-user/ca.pem"', "names an unknown home folder"),
        (LEDGER.replace("https:", "http:"), '"demo-ca.pem"', "starts with https://"),
        (ORDERS, '"demo-ca.pem"', "starts with https://"),
    ],
    ids=["empty", "number", "newline", "unknown-user", "http", "kubernetes"],
)
def test_a_path_that_cannot_apply_is_refused_in_one_line(tmp_path, entry, value, expected):
    """Fails if a path that cannot apply loads, or its refusal is not one line naming the key."""
    with pytest.raises(RegistryError) as caught:
        load_registry(_write(tmp_path, f"{entry}{KEY} = {value}\n"))
    message = str(caught.value)
    assert KEY in message
    assert expected in message
    assert _one_line(message)


@every_connection
def test_each_connection_trusts_the_named_file(tmp_path, built, kind):
    """Fails if the file is not added to the default authorities, any verification is relaxed,
    or a service naming no file gets any changed argument."""
    (tmp_path / "demo-ca.pem").write_text(CERTIFICATE)
    seen, client = _app(tmp_path)
    for name in ("demo-ledger", "demo-plain", "demo-ledger"):
        assert _call(client, kind, name).status_code == 200
    first, plain, third = built
    default = httpx.create_ssl_context(trust_env=False)
    expected = [*default.get_ca_certs(binary_form=True), ssl.PEM_cert_to_DER_cert(CERTIFICATE)]
    for kwargs in (first, third):
        context = kwargs["verify"]
        assert isinstance(context, ssl.SSLContext)
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True
        assert context.verify_flags == default.verify_flags
        assert sorted(context.get_ca_certs(binary_form=True)) == sorted(expected)
    assert set(plain) == {"transport", "trust_env", "follow_redirects", "timeout"}
    assert plain == {key: value for key, value in first.items() if key != "verify"}
    assert seen


def test_a_typed_address_never_uses_a_services_file(tmp_path, built):
    """Fails if the check of a typed address borrows a registered service's file."""
    (tmp_path / "demo-ca.pem").write_text(CERTIFICATE)
    seen, client = _app(tmp_path)
    body = {"addresses": [LEDGER_ADDRESS]}
    assert client.post(ADDRESS_CHECK_PATH, headers=HEADERS, json=body).status_code == 200
    assert {r.url.host for r in seen} == {"ledger.example.test"}
    assert len(built) == 1
    assert "verify" not in built[0]


@every_connection
@pytest.mark.parametrize(
    ("spoiled", "problem"),
    [
        ("missing", "was not found"),
        ("unreadable", "cannot be read"),
        ("directory", "cannot be read"),
        (b"", "is not a PEM certificate"),
        (b"invented text\n", "is not a PEM certificate"),
        (bytes(range(256)), "is not a PEM certificate"),
        (CERTIFICATE.replace("MIIB", "AAAA", 1).encode(), "is not a PEM certificate"),
    ],
    ids=["missing", "unreadable", "directory", "empty", "text", "binary", "broken"],
)
def test_a_file_gone_bad_is_refused_before_any_connection(
    tmp_path, monkeypatch, built, kind, spoiled, problem
):
    """Fails if a file that goes bad is still trusted, the default list is used in its place,
    anything is contacted, or the answer is not the one line naming the file."""
    file = tmp_path / "demo-ca.pem"
    file.write_text(CERTIFICATE)
    checked = []

    def address_check(service):
        checked.append(service.name)
        return SimpleNamespace(state=CATALOG_RUNNING)

    seen, client = _app(tmp_path, address_check=address_check)
    assert _call(client, kind).status_code == 200
    before = (len(seen), len(built), len(checked))
    assert before[0] >= 1
    assert before[1:] == (1, 0 if kind == "probe" else 1)

    if spoiled == "unreadable":
        real = Path.read_bytes

        def read_bytes(self):
            if self == file:
                raise PermissionError(13, "Permission denied")
            return real(self)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
    else:
        file.unlink()
        if spoiled == "directory":
            file.mkdir()
        elif spoiled != "missing":
            file.write_bytes(spoiled)

    answer = _call(client, kind)
    assert answer.status_code == 422
    assert answer.text == (
        f"refused: demo-ledger: trusted certificate file {file} {problem}; nothing was sent"
    )
    assert (len(seen), len(built), len(checked)) == before


def test_a_file_with_text_around_the_certificate_is_accepted(tmp_path, built):
    """Fails if a comment line, even a non-ASCII one, makes a good file refused."""
    text = f"# Autorité inventée\n{CERTIFICATE}# end\n"
    (tmp_path / "demo-ca.pem").write_text(text, encoding="utf-8")
    _, client = _app(tmp_path)
    assert _call(client, "spec").status_code == 200
    trusted = built[0]["verify"].get_ca_certs(binary_form=True)
    assert ssl.PEM_cert_to_DER_cert(CERTIFICATE) in trusted


@pytest.mark.parametrize("kind", ["relay", "spec"])
def test_a_redirect_is_not_followed_with_the_trust(tmp_path, kind):
    """Fails if a redirect to another host causes a second request."""
    (tmp_path / "demo-ca.pem").write_text(CERTIFICATE)
    elsewhere = {"location": "https://elsewhere.example.test/items"}
    seen, client = _app(tmp_path, lambda _: httpx.Response(302, headers=elsewhere))
    _call(client, kind)
    assert [r.url.host for r in seen] == ["ledger.example.test"]


def test_an_edit_keeps_the_path_and_can_change_it(tmp_path, built):
    """Fails if an edit of another key drops the path, the path cannot be edited, or the next
    call still uses the old file."""
    old, new = tmp_path / "demo-ca.pem", tmp_path / "demo-new-ca.pem"
    old.write_text(CERTIFICATE)
    new.write_text(CERTIFICATE)
    _, client = _app(tmp_path)

    def edit(values: dict):
        body = {"name": "demo-ledger", "values": values}
        preview = client.post(EDIT_PREVIEW_PATH, headers=HEADERS, json=body)
        assert preview.status_code == 200
        body["proof"] = preview.json()["proof"]
        assert client.post(EDIT_APPLY_PATH, headers=HEADERS, json=body).status_code == 200
        return load_registry(tmp_path / "services.toml")[0]

    edited = edit({"environment": "staging"})
    assert (edited.environment, edited.trusted_certificate_file) == ("staging", old)
    edited = edit({KEY: new.name})
    assert (edited.environment, edited.trusted_certificate_file) == ("staging", new)
    old.unlink()
    assert _call(client, "spec").status_code == 200
    assert "verify" in built[-1]


def test_the_page_add_refuses_the_key(tmp_path):
    """Fails if the add preview accepts the key, drops it silently or changes the file."""
    _, client = _app(tmp_path)
    before = (tmp_path / "services.toml").read_bytes()
    entry = {
        "name": "demo-new", "address": "https://new.example.test",
        "openapiPath": "/openapi.json", "environment": "dev",
    }
    accepted = client.post("/services/preview", headers=HEADERS, json={"entry": entry})
    assert accepted.status_code == 200
    entry[KEY] = "demo-ca.pem"
    refused = client.post("/services/preview", headers=HEADERS, json={"entry": entry})
    assert refused.status_code == 422
    assert _one_line(refused.text)
    assert (tmp_path / "services.toml").read_bytes() == before


@pytest.mark.parametrize("name", ["docs/SETUP.md", "docs/DESIGN.md"])
def test_the_documents_name_the_key(name):
    """Fails if either document omits the key."""
    assert f"`{KEY}`" in (ROOT / name).read_text(encoding="utf-8")
