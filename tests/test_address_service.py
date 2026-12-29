"""Address entries in the services file: they load and list;
the page adds them; forward and up check them.
In-process only; kubectl is reached only through the one fake in tests/conftest.py, and no test
resolves a host name or reaches an address."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli, registry
from portdeck.forward import REASON_NOT_ANSWERING
from portdeck.proxy import build_app
from portdeck.registry import RegistryError, Service, load_registry, parse_registry
from portdeck.settings import Settings

ADDRESS = "http://127.0.0.1:18090"
ORDERS_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = {port}\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
KEY_LINES = {
    "context": 'context = "invented-ctx-east"\n',
    "namespace": 'namespace = "demo"\n',
    "target": 'target = "svc/demo-ledger"\n',
    "remotePort": "remotePort = 8080\n",
    "localPort": "localPort = 18091\n",
}


def _orders(port: int = 18080) -> str:
    return ORDERS_TOML.replace("{port}", str(port))


def _ledger(address: str = ADDRESS, extra: str = "", read_only: bool = True, name="demo-ledger"):
    lines = f'[[services]]\nname = "{name}"\naddress = "{address}"\n{extra}environment = "dev"\n'
    return lines + ("readOnly = true\n" if read_only else "")


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(text)
    return path


def _parse(text: str) -> tuple[Service, ...]:
    return parse_registry(text.encode("utf-8"), Path("/invented/services.toml"))


def test_an_address_entry_loads_with_no_kubernetes_fields(tmp_path):
    """Fails if an address entry does not load as one Service with address set and None for
    every Kubernetes field, or if its openapi keys are not handled as for any service."""
    loaded = load_registry(_write(tmp_path, _ledger(extra='openapiPath = "/openapi.json"\n')))
    assert loaded == (
        Service(
            name="demo-ledger",
            context=None,
            namespace=None,
            target=None,
            remote_port=None,
            local_port=None,
            openapi_path="/openapi.json",
            environment="dev",
            read_only=True,
            address=ADDRESS,
        ),
    )
    (bare,) = load_registry(_write(tmp_path, _ledger()))
    assert bare.openapi_path is None and bare.openapi_file is None
    (filed,) = load_registry(_write(tmp_path, _ledger(extra='openapiFile = "specs/ledger.json"\n')))
    assert filed.openapi_file == tmp_path / "specs" / "ledger.json"
    assert filed.openapi_path is None


def test_a_mixed_file_loads_in_order_and_leaves_the_kubernetes_entry_unchanged(tmp_path):
    """Fails if an address entry beside a Kubernetes entry changes how the Kubernetes entry
    loads, or the file order."""
    mixed = load_registry(_write(tmp_path, _orders() + "\n" + _ledger()))
    (alone,) = load_registry(_write(tmp_path, _orders()))
    assert [s.name for s in mixed] == ["demo-orders", "demo-ledger"]
    assert mixed[0] == alone
    assert mixed[0].address is None
    assert mixed[1].address == ADDRESS


REFUSED_ADDRESSES = [
    "ftp://demo.invalid/",
    "127.0.0.1:18090",
    "http:///api",
    "http://user:secret@127.0.0.1:18090",
    "http://user@127.0.0.1:18090",
    "http://127.0.0.1:18090/?a=1",
    "http://127.0.0.1:18090/#top",
    "http://127.0.0.1:99999",
    "",
]
REFUSED_TEXTS = (
    [_ledger(address) for address in REFUSED_ADDRESSES]
    + ['[[services]]\nname = "demo-ledger"\naddress = 18090\nenvironment = "dev"\nreadOnly = true\n']
    + [_ledger(extra=KEY_LINES[key]) for key in registry.KUBERNETES_KEYS]
    + [_ledger(read_only=False)]
)


@pytest.mark.parametrize("text", REFUSED_TEXTS)
def test_an_invalid_address_entry_is_refused_in_one_line(text):
    """Fails if a bad address, an address beside a Kubernetes key, or a missing readOnly loads,
    or is refused other than in one line naming the service."""
    with pytest.raises(RegistryError) as caught:
        _parse(text)
    message = str(caught.value)
    assert "\n" not in message
    assert message.startswith("service demo-ledger: ")


@pytest.mark.parametrize(
    "address",
    [
        "http://127.0.0.1:18080",
        "http://localhost:18080",
        "http://[::1]:18080",
        "http://127.4.5.6:18080",
    ],
)
@pytest.mark.parametrize("ledger_first", [True, False])
def test_a_loopback_address_on_a_forwarded_port_is_refused(address, ledger_first):
    """Fails if a loopback address on another service's localPort loads, in either file order."""
    parts = [_ledger(address), _orders()]
    text = "\n".join(parts if ledger_first else parts[::-1])
    with pytest.raises(RegistryError) as caught:
        _parse(text)
    assert str(caught.value).startswith("service demo-ledger: ")
    assert "demo-orders" in str(caught.value)


@pytest.mark.parametrize(
    ("port", "address"), [(80, "http://localhost"), (443, "https://localhost/api")]
)
def test_a_loopback_address_with_no_port_counts_its_scheme_default(port, address):
    """Fails if http with no port is not taken as 80, or https as 443."""
    with pytest.raises(RegistryError) as caught:
        _parse(_orders(port) + "\n" + _ledger(address))
    assert str(caught.value).startswith("service demo-ledger: ")


def test_a_non_loopback_address_may_share_a_forwarded_port_number():
    """Fails if an address naming another host is refused for its port number."""
    loaded = _parse(_orders() + "\n" + _ledger("http://demo.invalid:18080"))
    assert [s.name for s in loaded] == ["demo-orders", "demo-ledger"]


def test_two_address_entries_load_and_a_repeated_name_is_refused():
    """Fails if two address entries cannot sit together, or one name may repeat."""
    loaded = _parse(_ledger() + "\n" + _ledger("http://demo.invalid/", name="demo-orders"))
    assert [s.name for s in loaded] == ["demo-ledger", "demo-orders"]
    with pytest.raises(RegistryError) as caught:
        _parse(_ledger() + "\n" + _ledger("http://demo.invalid/"))
    assert str(caught.value) == "service demo-ledger: name is used more than once"


@pytest.fixture
def mixed(tmp_path, monkeypatch):
    """Points the commands at a Kubernetes entry plus an address entry; records the server."""
    path = _write(tmp_path, _orders() + "\n" + _ledger())
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def test_up_accepts_a_file_holding_an_address_entry_and_checks_it_once(
    mixed, kubectl, port_check, capsys
):
    """Fails if up refuses a file holding an address entry, checks it other than once, or runs
    kubectl for it. Intended change: up's interim refusal of address entries is lifted."""
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    captured = capsys.readouterr()
    assert cli.ADDRESS_NOT_YET.format(name="demo-ledger", command="up") not in captured.err
    assert port_check.reached == [ADDRESS]
    assert all(argv[-2] == "svc/demo-orders" for argv in kubectl.calls)
    assert not any("demo-ledger" in a or ADDRESS in a for argv in kubectl.calls for a in argv)
    line = "demo-ledger\tnot-answering\t1\t" + REASON_NOT_ANSWERING
    assert line in captured.out.splitlines()
    assert len(mixed) == 1


def test_services_lists_an_address_entry_with_its_address_as_target(mixed, monkeypatch, capsys):
    """Fails if the listing changes the Kubernetes row, or the address row is not its name,
    environment, address in the target column and access, with every other cell empty."""
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "*")
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 0
    out = capsys.readouterr().out
    assert out == (
        cli.SERVICES_HEADER + "\n"
        "demo-orders\tdev\tinvented-ctx-east\tdemo\tsvc/demo-orders\t18080->8080\tread-write\t"
        "denied\n"
        "demo-ledger\tdev\t\t\thttp://127.0.0.1:18090\t\tread-only\t\n"
    )
    assert all(len(line.split("\t")) == 8 for line in out.splitlines())


def _client(path: Path) -> tuple[TestClient, str]:
    settings = Settings(port=9123, registry_path=path, page_add_service=True)
    app = build_app(load_registry(path), settings, services_file=path)
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    return client, page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


LEDGER_ENTRY = {"name": "demo-ledger", "address": ADDRESS, "environment": "dev"}


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("entry", [LEDGER_ENTRY, LEDGER_ENTRY | {"readOnly": True}])
def test_the_page_adds_an_address_entry(tmp_path, kubectl, batch, entry):
    """Fails if preview then add, single or batch, refuses an address entry, or the file does
    not then load it with its address and no local port."""
    path = _write(tmp_path, _orders())
    client, token = _client(path)
    body = {"entries": [entry]} if batch else {"entry": entry}
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    shown = client.post("/services/preview", headers=headers, json=body)
    assert shown.status_code == 200
    proof = {"proof": shown.json()["proof"]}
    response = client.post("/services/add", headers=headers, json=body | proof)
    assert response.status_code == 200
    assert response.text == (
        "services added: demo-ledger" if batch else "service added: demo-ledger"
    )
    added = load_registry(path)[-1]
    assert added.address == ADDRESS
    assert added.local_port is None
    assert kubectl.calls == []


def test_the_docs_describe_the_address_key():
    """Fails if SETUP.md's services-file section does not describe `address`, or DESIGN.md
    still says every target is a Kubernetes service."""
    root = Path(__file__).resolve().parent.parent
    setup = (root / "docs" / "SETUP.md").read_text()
    section = setup.split("## The services file", 1)[1].split("\n## ", 1)[0]
    for phrase in [
        "`address`",
        "`http://` or `https://`",
        "user name or password",
        "query or fragment",
        "`readOnly` is still required",
    ]:
        assert phrase in section
    design = (root / "docs" / "DESIGN.md").read_text()
    assert "All targets are Kubernetes services" not in design
    assert "out of scope" not in design
    assert "`address` key" in design
