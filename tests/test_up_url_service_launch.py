"""`up` checks each address entry once at launch, through the one kubectl fake and the one port
stand-in in tests/conftest.py; no test reaches an address."""

import threading
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import REASON_ANSWERED, REASON_NOT_ANSWERING

ADDRESS = "http://127.0.0.1:18090"
ORDERS_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
LEDGER_TOML = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    f'address = "{ADDRESS}"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
SERVICES_TOML = ORDERS_TOML + "\n" + LEDGER_TOML
DESIGN = Path(__file__).resolve().parent.parent / "docs" / "DESIGN.md"


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


def _no_address_in_kubectl(kubectl) -> None:
    assert not any("demo-ledger" in a or ADDRESS in a for argv in kubectl.calls for a in argv)


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Writes the invented services file; the test supplies the server runner via the returned
    setter."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")

    def use(runner, text: str = SERVICES_TOML) -> None:
        path.write_text(text)
        monkeypatch.setattr(cli, "_run_server", runner)

    return use


def _up(*names: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(["up", *names])
    return caught.value.code


@pytest.mark.parametrize("answering", [True, False])
@pytest.mark.parametrize("defer", ["0", "1"])
def test_up_checks_the_address_entry_once_whatever_the_defer_setting(
    runs, kubectl, port_check, monkeypatch, defer, answering
):
    """Fails if up does not check the address entry exactly once at launch, runs kubectl for it,
    starts the Kubernetes forward other than the setting says, shows a state other than the
    check's answer, or checks again when /status is read."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", defer)
    if answering:
        port_check.answering.add(ADDRESS)
    expected = (
        ("running", REASON_ANSWERED) if answering else ("not-answering", REASON_NOT_ANSWERING)
    )

    def runner(app, host, port):
        _join_worker()
        assert port_check.reached == [ADDRESS]
        if defer == "1":
            assert kubectl.calls == []
        else:
            assert [argv[-2] for argv in kubectl.calls] == ["svc/demo-orders"]
        _no_address_in_kubectl(kubectl)
        client = _client(app)
        headers = {"x-portdeck-token": _token(client)}
        statuses = client.get("/status", headers=headers).json()
        (ledger,) = [s for s in statuses if s["name"] == "demo-ledger"]
        assert (ledger["state"], ledger["reason"]) == expected
        for _ in range(5):
            assert client.get("/status", headers=headers).status_code == 200
        assert port_check.reached == [ADDRESS, ADDRESS]
        raise KeyboardInterrupt

    runs(runner)
    assert _up() == 0


@pytest.mark.parametrize(
    ("names", "targets"), [(["demo-orders"], ["svc/demo-orders"]), (["demo-ledger"], [])]
)
def test_named_up_checks_the_address_entry_once(
    runs, kubectl, port_check, monkeypatch, names, targets
):
    """Fails if a named, deferred up checks the address entry other than once, even when it is
    the one named, or starts a Kubernetes forward that was not named."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        assert port_check.reached == [ADDRESS]
        assert [argv[-2] for argv in kubectl.calls] == targets
        _no_address_in_kubectl(kubectl)
        raise KeyboardInterrupt

    runs(runner)
    assert _up(*names) == 0


def test_a_kubernetes_only_deferred_up_checks_nothing(runs, kubectl, port_check, monkeypatch):
    """Fails if a deferred up on a Kubernetes-only file checks an address or runs kubectl."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        assert port_check.reached == []
        assert kubectl.calls == []
        raise KeyboardInterrupt

    runs(runner, ORDERS_TOML)
    assert _up() == 0


def test_design_records_the_launch_check():
    """Fails if docs/DESIGN.md does not record that up checks every address entry once."""
    text = " ".join(DESIGN.read_text().split())
    assert (
        "`portdeck up` also takes a services file's address entries. At launch it checks every "
        "address entry in the file once"
    ) in text
