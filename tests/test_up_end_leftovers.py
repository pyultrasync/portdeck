import json
import os
from pathlib import Path

import pytest

from portdeck import claim, cli, forward, settings
from portdeck.forward import (
    LEFTOVER_NOT_ENDED,
    LEFTOVER_OTHER,
    kill_argv,
    lsof_argv,
    ps_argv,
)
from portdeck.registry import Service
from portdeck.settings import SettingsError, load_settings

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
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)

DEMO_ORDERS = Service(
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
RECORDED = forward.kubectl_argv(DEMO_ORDERS)
DESIGN = Path(__file__).resolve().parent.parent / "docs" / "DESIGN.md"


@pytest.fixture
def services(tmp_path, monkeypatch):
    """Writes the invented services file and points the settings at it."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_UP_END_LEFTOVERS", raising=False)
    return path


@pytest.fixture
def served(monkeypatch) -> list:
    ports = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: ports.append(port))
    return ports


def _code(argv: list[str]) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _line(pid, argv) -> str:
    return json.dumps({"pid": pid, "argv": argv}) + "\n"


def _seed(services: Path, *lines: str) -> None:
    claim.claim_path(services).write_text("".join(lines))


def test_the_setting_is_on_by_default():
    """Fails if PORTDECK_UP_END_LEFTOVERS is off when unset."""
    assert load_settings({}).up_end_leftovers is True


@pytest.mark.parametrize(
    "word,expected",
    [(w, True) for w in settings.SWITCH_ON] + [(w, False) for w in settings.SWITCH_OFF],
)
def test_switch_words(word, expected):
    """Fails if a switch word is misread or a bad value is not refused by name."""
    assert load_settings({"PORTDECK_UP_END_LEFTOVERS": word}).up_end_leftovers is expected
    with pytest.raises(SettingsError) as caught:
        load_settings({"PORTDECK_UP_END_LEFTOVERS": "maybe"})
    assert str(caught.value).startswith("PORTDECK_UP_END_LEFTOVERS ")


def test_off_with_leftovers_makes_no_lookup_and_no_signal(
    services, served, os_commands, monkeypatch
):
    """Fails if `up` with the setting off looks up or signals any recorded process."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "0")
    _seed(services, _line(4242, RECORDED))
    assert _code(["up"]) == 0
    assert os_commands.calls == []


def test_on_ends_a_recorded_id_still_running_its_command(
    services, served, os_commands, monkeypatch, capsys
):
    """Fails if a recorded id still running its exact command is not sent SIGTERM and named."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    _seed(services, _line(4242, RECORDED))
    os_commands.answer(ps_argv(4242), (0, " ".join(RECORDED) + "\n"))
    os_commands.answer(kill_argv(4242), (0, ""))
    assert _code(["up"]) == 0
    assert os_commands.calls == [ps_argv(4242), kill_argv(4242)]
    assert "portdeck: ended leftover forward 4242\n" in capsys.readouterr().err


def test_on_leaves_a_reused_id_alone_and_names_it(
    services, served, os_commands, monkeypatch, capsys
):
    """Fails if a recorded id now running another command is signalled or not named."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    _seed(services, _line(4243, RECORDED))
    os_commands.answer(ps_argv(4243), (0, "python3 -m http.server 18080\n"))
    assert _code(["up"]) == 0
    assert os_commands.calls == [ps_argv(4243)]
    assert kill_argv(4243) not in os_commands.calls
    assert "portdeck: " + LEFTOVER_OTHER.format(pid=4243) in capsys.readouterr().err


def test_on_never_looks_up_an_unrecorded_port_holder(
    services, served, os_commands, port_check, monkeypatch
):
    """Fails if any id not validly recorded, or the port's holder, is looked up or signalled."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    port_check.taken.add(18080)
    _seed(
        services,
        "not json at all\n",
        _line(0, RECORDED),
        _line(1, RECORDED),
        _line(-1, RECORDED),
        _line("4244", RECORDED),
        _line(4245, []),
        _line(4242, RECORDED),
    )
    os_commands.answer(ps_argv(4242), (0, " ".join(RECORDED) + "\n"))
    os_commands.answer(kill_argv(4242), (0, ""))
    assert _code(["up"]) == 0
    assert os_commands.calls == [ps_argv(4242), kill_argv(4242)]


def test_on_refused_claim_makes_no_lookup(services, served, os_commands, monkeypatch):
    """Fails if `up` refused for a held claim looks up any recorded process."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    _seed(services, _line(4242, RECORDED))
    held = claim.take(services)
    try:
        assert _code(["up"]) == 2
        assert os_commands.calls == []
    finally:
        claim.release(held)


def test_on_refused_dashboard_port_makes_no_lookup(
    services, served, os_commands, port_check, monkeypatch
):
    """Fails if `up` refused for a taken dashboard port looks up any recorded process."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    port_check.taken.add(9123)
    port_check.holder(9123, None)
    _seed(services, _line(4242, RECORDED))
    assert _code(["up"]) == 2
    assert os_commands.calls == [lsof_argv(9123)]


@pytest.mark.parametrize("gone", [(1, ""), None])
def test_a_gone_id_is_skipped_silently(
    gone, services, served, os_commands, monkeypatch, capsys
):
    """Fails if a recorded id that ps no longer finds is signalled or reported."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    _seed(services, _line(4242, RECORDED))
    os_commands.answer(ps_argv(4242), gone)
    assert _code(["up"]) == 0
    assert os_commands.calls == [ps_argv(4242)]
    assert "leftover" not in capsys.readouterr().err


def test_a_failed_kill_is_named(services, served, os_commands, monkeypatch, capsys):
    """Fails if a SIGTERM that kill could not send is not named."""
    monkeypatch.setenv("PORTDECK_UP_END_LEFTOVERS", "on")
    _seed(services, _line(4242, RECORDED))
    os_commands.answer(ps_argv(4242), (0, " ".join(RECORDED) + "\n"))
    os_commands.answer(kill_argv(4242), (1, ""))
    assert _code(["up"]) == 0
    assert LEFTOVER_NOT_ENDED.format(pid=4242) in capsys.readouterr().err


def test_recorded_round_trips_record_and_skips_malformed(services):
    """Fails if claim.recorded does not read back what record wrote or admits a malformed line."""
    fd = claim.take(services)
    try:
        claim.record(fd, [(40002, ["kubectl", "b"]), (40001, ["kubectl", "a"])])
        expected = [(40001, ["kubectl", "a"]), (40002, ["kubectl", "b"])]
        assert claim.recorded(fd) == expected
        size = os.fstat(fd).st_size
        junk = (
            "{broken\n"
            + "[1, 2]\n"
            + _line(True, ["kubectl"])
            + _line(0, ["kubectl"])
            + _line(1, ["kubectl"])
            + _line(-5, ["kubectl"])
            + _line("40003", ["kubectl"])
            + _line(40004, [])
            + _line(40005, "kubectl")
            + _line(40006, ["kubectl", 7])
            + json.dumps({"pid": 40007}) + "\n"
        )
        os.pwrite(fd, junk.encode(), size)
        assert claim.recorded(fd) == expected
    finally:
        claim.release(fd)


def test_argvs_are_exact():
    """Fails if the ps or kill argv changes shape."""
    assert ps_argv(4242) == ["ps", "-ww", "-o", "args=", "-p", "4242"]
    assert kill_argv(4242) == ["kill", "-TERM", "4242"]


def test_the_seam_is_the_conftest_fake(os_commands):
    """Fails if _run_once is not the conftest fake or the fake answers an unscripted argv."""
    assert forward._run_once == os_commands.run
    with pytest.raises(AssertionError):
        forward._run_once(["ps", "-ww", "-o", "args=", "-p", "9999"])


def test_design_states_leftover_ending():
    """Fails if DESIGN.md does not state the leftover setting and its record-only rule."""
    text = " ".join(DESIGN.read_text().split())
    assert "No process id that is not in the record is ever looked up or signalled" in text
    assert "`PORTDECK_UP_END_LEFTOVERS`" in text
