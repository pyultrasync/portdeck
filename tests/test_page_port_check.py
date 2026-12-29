from pathlib import Path

import pytest

from portdeck import claim, cli, ports
from portdeck.forward import lsof_argv, port_holder

DESIGN = Path(__file__).resolve().parent.parent / "docs" / "DESIGN.md"
BOTH = [("127.0.0.1", 9123), ("0.0.0.0", 9123)]
HELD = [("taken", "127.0.0.1"), ("wildcard", "0.0.0.0")]
COMMANDS = ["serve", "up"]
SERVICES_TOML = (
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


@pytest.fixture
def target(tmp_path, monkeypatch):
    """Points the settings at a services file that does not exist yet."""
    path = tmp_path / "cfg" / "services.toml"
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    return path


@pytest.fixture
def served(monkeypatch) -> list:
    seen = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: seen.append(port))
    return seen


def _code(argv: list[str]) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _assert_nothing_made(target: Path, served: list, kubectl) -> None:
    assert served == []
    assert kubectl.calls == []
    assert not target.exists()
    assert not target.parent.exists()
    assert not claim.claim_path(target).exists()


def test_the_probes_are_the_conftest_fake(port_check):
    """Fails if a test can reach a real port probe instead of the conftest fake."""
    assert ports.bindable == port_check.bindable
    assert ports.port_free == port_check.free


def test_the_page_hosts_are_loopback_then_wildcard():
    """Fails if the probed hosts or their order change."""
    assert ports.PAGE_HOSTS == ("127.0.0.1", "0.0.0.0")
    assert ports.WILDCARD_HOST == "0.0.0.0"


def test_a_free_port_is_held_on_no_host(port_check):
    """Fails if a free port is reported held or either host is not probed."""
    assert ports.held_on(9123) is None
    assert port_check.bound == BOTH
    assert port_check.asked == []


def test_a_loopback_holder_is_reported_first(port_check):
    """Fails if a port held on loopback is not reported at once."""
    port_check.taken.add(9123)
    assert ports.held_on(9123) == "127.0.0.1"
    assert port_check.bound == [("127.0.0.1", 9123)]


def test_a_wildcard_only_holder_is_found(port_check):
    """Fails if a port held only on the wildcard address is reported free."""
    port_check.wildcard.add(9123)
    assert ports.held_on(9123) == "0.0.0.0"
    assert port_check.bound == BOTH


def test_the_lsof_argv_is_exact():
    """Fails if the lsof argv changes shape."""
    assert lsof_argv(9123) == ["lsof", "-nP", "-iTCP:9123", "-sTCP:LISTEN", "-Fc"]


def test_the_holder_is_the_name_lsof_shows(port_check, os_commands):
    """Fails if the listener's name is not read through the one command seam."""
    port_check.holder(9123, "demo-server")
    assert port_holder(9123) == "demo-server"
    assert os_commands.calls == [lsof_argv(9123)]


@pytest.mark.parametrize("answer", [None, (1, ""), (0, "p40001\n"), (0, "p40001\nc \n")])
def test_an_unreadable_holder_is_none(answer, os_commands):
    """Fails if an unreadable holder gives a name or raises."""
    os_commands.answer(lsof_argv(9123), answer)
    assert port_holder(9123) is None


def test_the_first_listed_holder_is_taken(os_commands):
    """Fails if a later listener's name is taken over the first."""
    os_commands.answer(lsof_argv(9123), (0, "p1\ncfirst\np2\ncsecond\n"))
    assert port_holder(9123) == "first"


def test_the_refusal_wording_is_exact():
    """Fails if the refusal line's wording changes."""
    assert cli.PAGE_PORT_HELD == "dashboard port {port} on {host} is already in use"
    assert cli.PAGE_PORT_HOLDER == "{line} by {holder}"


@pytest.mark.parametrize(("held", "host"), HELD)
@pytest.mark.parametrize("command", COMMANDS)
def test_a_held_page_port_is_refused_with_no_file(
    command, held, host, target, served, port_check, kubectl, capsys
):
    """Fails if a held page port does not exit 2 with one line, or anything is made or started."""
    getattr(port_check, held).add(9123)
    port_check.holder(9123, None)
    assert _code([command]) == 2
    captured = capsys.readouterr()
    assert captured.err == f"portdeck: dashboard port 9123 on {host} is already in use\n"
    assert captured.out == ""
    _assert_nothing_made(target, served, kubectl)


@pytest.mark.parametrize(("held", "host"), HELD)
@pytest.mark.parametrize("command", COMMANDS)
def test_the_refusal_names_a_readable_holder(
    command, held, host, target, served, port_check, kubectl, capsys
):
    """Fails if the one refusal line does not name the holder lsof reads."""
    getattr(port_check, held).add(9123)
    port_check.holder(9123, "demo-server")
    assert _code([command]) == 2
    captured = capsys.readouterr()
    assert captured.err == (
        f"portdeck: dashboard port 9123 on {host} is already in use by demo-server\n"
    )
    assert captured.out == ""
    _assert_nothing_made(target, served, kubectl)


@pytest.mark.parametrize("command", COMMANDS)
def test_an_lsof_that_cannot_run_still_refuses(
    command, target, served, port_check, os_commands, kubectl, capsys
):
    """Fails if an lsof that cannot run changes the exit code or adds a holder to the line."""
    port_check.taken.add(9123)
    os_commands.answer(lsof_argv(9123), None)
    assert _code([command]) == 2
    assert capsys.readouterr().err == (
        "portdeck: dashboard port 9123 on 127.0.0.1 is already in use\n"
    )
    _assert_nothing_made(target, served, kubectl)


def test_serve_with_a_free_page_port_serves(target, served, port_check, os_commands):
    """Fails if `serve` with a free page port does not check both hosts and serve."""
    target.parent.mkdir()
    target.write_text(SERVICES_TOML)
    assert _code(["serve"]) == 0
    assert served == [9123]
    assert port_check.bound == BOTH
    assert os_commands.calls == []


def test_up_with_a_free_page_port_creates_the_file_and_serves(
    target, served, port_check, os_commands
):
    """Fails if `up` with a free page port does not check both hosts, create the file and serve."""
    assert _code(["up"]) == 0
    assert served == [9123]
    assert target.exists()
    assert port_check.bound == BOTH
    assert os_commands.calls == []


def test_the_design_describes_the_page_port_check():
    """Fails if DESIGN.md stops stating the wildcard probe, the lsof call or both commands."""
    design = DESIGN.read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert "`0.0.0.0`" in section
    assert "`lsof -nP -iTCP:<port> -sTCP:LISTEN -Fc`" in section
    assert "`portdeck serve` or `portdeck up`" in section
