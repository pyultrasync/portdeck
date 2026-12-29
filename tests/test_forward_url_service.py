"""Address services under `portdeck forward`, through the one kubectl fake and the one port
stand-in in tests/conftest.py; no test resolves a name or reaches an address."""

from pathlib import Path

import pytest

from portdeck import cli, ports
from portdeck.forward import (
    LIVE_REASONS,
    LIVE_STATES,
    REASON_ANSWERED,
    REASON_NOT_ANSWERING,
    STATES,
    LiveState,
    Outcome,
    Stop,
    forward_all,
)
from portdeck.proxy import FORWARD_PHRASES
from portdeck.registry import Service

ROOT = Path(__file__).resolve().parents[1]
ADDRESS = "http://127.0.0.1:18090"
AUDIT_ADDRESS = "http://127.0.0.1:18091"
LEDGER = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path=None,
    environment="dev",
    read_only=True,
    address=ADDRESS,
)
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


def _orders(port: int = 18080) -> str:
    return ORDERS_TOML.replace("{port}", str(port))


def _ledger(address: str = ADDRESS, name: str = "demo-ledger") -> str:
    return (
        f'[[services]]\nname = "{name}"\naddress = "{address}"\n'
        'environment = "dev"\nreadOnly = true\n'
    )


def _write(directory: Path, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "services.toml"
    path.write_text(text)
    return path


def _forward(monkeypatch, path: Path, deny: str | None = None) -> int:
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    if deny is None:
        monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_CONTEXT_DENY", deny)
    with pytest.raises(SystemExit) as caught:
        cli.main(["forward"])
    return caught.value.code


def test_the_stand_in_answers_every_address_check(port_check):
    """Fails if any test could reach an address because ports.answers is not the stand-in."""
    assert ports.answers == port_check.answers


def test_address_target_takes_the_port_or_the_scheme_default():
    """Fails if the connect check dials other than the address's port, or its scheme's default
    when none is given."""
    assert ports.address_target("http://127.0.0.1:18090") == ("127.0.0.1", 18090)
    assert ports.address_target("https://demo.invalid/api") == ("demo.invalid", 443)
    assert ports.address_target("http://[::1]") == ("::1", 80)


def test_an_answering_address_is_running_with_no_kubectl(kubectl, port_check):
    """Fails if an answering address is not running with the answered reason, or if checking it
    starts kubectl, asks a local port or checks other than once."""
    port_check.answering.add(ADDRESS)
    stop = Stop()
    outcomes = forward_all([LEDGER], (), stop=stop)
    assert tuple(outcomes) == (Outcome("demo-ledger", "running", 1, REASON_ANSWERED),)
    assert stop.live() == {"demo-ledger": LiveState("running", REASON_ANSWERED)}
    assert kubectl.calls == []
    assert port_check.reached == [ADDRESS]
    assert port_check.asked == []


def test_a_silent_address_is_not_answering(kubectl, port_check):
    """Fails if an address nothing answers at is not reported not-answering, or starts kubectl."""
    stop = Stop()
    outcomes = forward_all([LEDGER], (), stop=stop)
    assert tuple(outcomes) == (
        Outcome("demo-ledger", "not-answering", 1, REASON_NOT_ANSWERING),
    )
    assert stop.live() == {"demo-ledger": LiveState("not-answering", REASON_NOT_ANSWERING)}
    assert kubectl.calls == []
    assert port_check.reached == [ADDRESS]
    assert port_check.asked == []


def test_the_new_state_and_reasons_are_closed_and_carry_no_address():
    """Fails if not-answering or the two address reasons leave the closed vocabularies, or a
    reason carries any part of an address."""
    assert "not-answering" in STATES
    assert "not-answering" in LIVE_STATES
    for reason in (REASON_ANSWERED, REASON_NOT_ANSWERING):
        assert reason in LIVE_REASONS
        for part in ("127.0.0.1", "18090", "http", ":"):
            assert part not in reason


def test_a_deny_everything_pattern_does_not_refuse_an_address(
    tmp_path, kubectl, port_check, monkeypatch, capsys
):
    """Fails if the context deny-list refuses an address service, which has no context."""
    port_check.answering.add(ADDRESS)
    (outcome,) = forward_all([LEDGER], ("*",))
    assert outcome.state == "running"
    assert _forward(monkeypatch, _write(tmp_path, _ledger()), deny="*") == 0
    assert capsys.readouterr().out == f"demo-ledger\trunning\t1\t{REASON_ANSWERED}\n"
    assert kubectl.calls == []


@pytest.mark.parametrize("answering", ["both", "one", "none"])
def test_an_address_only_file_prints_its_rows_and_exits(
    tmp_path, kubectl, port_check, monkeypatch, capsys, answering
):
    """Fails if a file of address entries does not print one row each in file order and exit 0
    only when every entry answers, or if any output carries an address or kubectl starts."""
    up = {"both": {ADDRESS, AUDIT_ADDRESS}, "one": {ADDRESS}, "none": set()}[answering]
    port_check.answering.update(up)
    path = _write(tmp_path, _ledger() + "\n" + _ledger(AUDIT_ADDRESS, name="demo-audit"))
    code = _forward(monkeypatch, path)
    assert code == (0 if answering == "both" else 1)

    def row(name: str, address: str) -> str:
        if address in up:
            return f"{name}\trunning\t1\t{REASON_ANSWERED}\n"
        return f"{name}\tnot-answering\t1\t{REASON_NOT_ANSWERING}\n"

    captured = capsys.readouterr()
    assert captured.out == row("demo-ledger", ADDRESS) + row("demo-audit", AUDIT_ADDRESS)
    both = captured.out + captured.err
    assert ADDRESS not in both
    assert "18091" not in both
    assert kubectl.calls == []


def test_a_mixed_run_forwards_kubernetes_as_before(
    tmp_path, kubectl, port_check, monkeypatch, capsys
):
    """Fails if an address entry beside a Kubernetes entry changes how the Kubernetes entry is
    forwarded, its row, the exit code or the order of rows."""
    alone = _forward(monkeypatch, _write(tmp_path / "alone", _orders()))
    alone_rows = capsys.readouterr().out.splitlines()
    alone_calls = list(kubectl.calls)
    kubectl.calls.clear()

    port_check.answering.add(ADDRESS)
    path = _write(tmp_path / "mixed", _orders() + "\n" + _ledger())
    mixed = _forward(monkeypatch, path)
    rows = capsys.readouterr().out.splitlines()
    assert alone == 1
    assert mixed == alone
    assert len(alone_rows) == 1
    assert rows[0] == alone_rows[0]
    assert rows[1] == "demo-ledger\trunning\t1\t" + REASON_ANSWERED
    assert len(rows) == 2
    assert kubectl.calls == alone_calls
    assert len(alone_calls) == 1


def test_the_page_has_a_phrase_for_not_answering():
    """Fails if the page has no plain phrase for the not-answering state."""
    assert FORWARD_PHRASES["not-answering"] == "Address is not answering"


def test_the_design_describes_address_services_in_forward():
    """Fails if docs/DESIGN.md stops describing how forward checks address entries, or still
    says forward refuses them."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "`portdeck forward` also takes a services file's address entries" in design
    assert "sending no bytes" in design
    assert (
        "`not-answering` with reason `nothing accepted a connection at the address`" in design
    )
    assert "`forward`, `serve` and `up` refuse" not in design
