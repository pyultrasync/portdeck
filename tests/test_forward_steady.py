"""PORTDECK_FORWARD_STEADY_SECONDS: a steady run gives a forward its attempt count back."""

from pathlib import Path

import pytest

from portdeck import cli, forward
from portdeck.forward import Outcome, forward_all, start_one, supervise
from portdeck.registry import Service
from portdeck.settings import DEFAULT_STEADY, STEADY_OFF, SettingsError, load_settings

ROOT = Path(__file__).resolve().parents[1]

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

RUN = (["Forwarding from 127.0.0.1:18080 -> 8080"], 1)
EXPIRED = (["error: You must be logged in to the server (Unauthorized)"], 1)
REFUSED = (
    "The connection to the server 127.0.0.1:6443 was refused - "
    "did you specify the right host or port?"
)
TARGET = "svc/demo-orders"


def _service() -> Service:
    return Service(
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


def _clock(durations):
    """Per forwarding run i, reads start=1000*i then end=1000*i+durations[i]."""
    reads = iter([t for i, d in enumerate(durations) for t in (1000 * i, 1000 * i + d)])
    return lambda: next(reads)


def _never_read():
    raise AssertionError("the clock was read with the setting off")


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """Writes the invented two-service file and clears the deny-list and steady setting."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_FORWARD_STEADY_SECONDS", raising=False)
    return path


def _run_cli(argv) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def test_blank_is_sixty_an_off_word_is_off_and_a_whole_number_is_read():
    """Fails if a blank setting is not DEFAULT_STEADY, an off word is not off or a padded whole
    number is not read."""
    assert load_settings({}).forward_steady == DEFAULT_STEADY
    for raw in ("", "  "):
        resolved = load_settings({"PORTDECK_FORWARD_STEADY_SECONDS": raw})
        assert resolved.forward_steady == DEFAULT_STEADY
    for word in STEADY_OFF:
        assert load_settings({"PORTDECK_FORWARD_STEADY_SECONDS": word}).forward_steady is None
    assert load_settings({"PORTDECK_FORWARD_STEADY_SECONDS": " 90 "}).forward_steady == 90


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "1.5", "60s"])
def test_a_bad_value_is_refused_in_one_line(raw):
    """Fails if a value that is not a whole number of at least 1 is not refused in one line."""
    with pytest.raises(SettingsError, match="^PORTDECK_FORWARD_STEADY_SECONDS ") as caught:
        load_settings({"PORTDECK_FORWARD_STEADY_SECONDS": raw})
    assert "\n" not in str(caught.value)


def test_off_is_inert_and_never_reads_the_clock(kubectl):
    """Fails if, with the setting off, the clock is read or the attempts or waits change."""
    for kwargs in ({}, {"steady": None}):
        kubectl.respond(TARGET, *[RUN] * 7)
        before = len(kubectl.calls)
        waits: list[float] = []
        outcome = supervise(_service(), sleep=waits.append, clock=_never_read, **kwargs)
        assert outcome == Outcome("demo-orders", "failed", 5, "")
        assert len(kubectl.calls) - before == 5
        assert waits == [1, 2, 4, 8]


@pytest.mark.parametrize("tick", [60, 100])
def test_steady_runs_keep_the_count_at_one(kubectl, tick):
    """Fails if a run lasting at least the setting does not put the count back after its wait."""
    kubectl.respond(TARGET, *[RUN] * 7, EXPIRED)
    waits: list[float] = []
    outcome = supervise(_service(), sleep=waits.append, steady=60, clock=_clock([tick] * 7))
    assert len(kubectl.calls) == 8
    assert waits == [1] * 7
    assert outcome.state == "needs-login" and outcome.attempts == 1


def test_quick_failures_still_stop_after_five(kubectl):
    """Fails if short runs with the setting on are not given up after 5 attempts as when off."""
    kubectl.respond(TARGET, *[RUN] * 7)
    waits: list[float] = []
    outcome = supervise(_service(), sleep=waits.append, steady=60, clock=_clock([10] * 7))
    assert len(kubectl.calls) == 5
    assert waits == [1, 2, 4, 8]
    kubectl.respond(TARGET, *[RUN] * 7)
    assert outcome == supervise(_service(), sleep=[].append, steady=None)


def test_a_steady_fifth_attempt_resets_the_count(kubectl):
    """Fails if a steady fifth run ends the forward instead of starting again at attempt 1."""
    kubectl.respond(TARGET, *[RUN] * 10)
    waits: list[float] = []
    clock = _clock([10, 10, 10, 10, 100, 10, 10, 10, 10, 10])
    outcome = supervise(_service(), sleep=waits.append, steady=60, clock=clock)
    assert len(kubectl.calls) == 10
    assert waits == [1, 2, 4, 8, 16, 1, 2, 4, 8]
    assert outcome == Outcome("demo-orders", "failed", 5, "")


def test_a_forward_that_never_ran_never_resets(kubectl):
    """Fails if a forward that never reported forwarding reads the clock or earns a reset."""
    kubectl.respond(TARGET, *[([REFUSED], 1)] * 7)
    reads: list[float] = []

    def clock() -> float:
        reads.append(0.0)
        return 0.0

    waits: list[float] = []
    supervise(_service(), sleep=waits.append, steady=60, clock=clock)
    assert len(kubectl.calls) == 5
    assert waits == [1, 2, 4, 8]
    assert reads == []


def test_start_one_and_forward_all_pass_steady_through(monkeypatch):
    """Fails if start_one or forward_all does not hand the setting on to supervise."""
    recorded: list[dict] = []

    def recorder(service, **kwargs):
        recorded.append(kwargs)
        return Outcome(service.name, "failed", 5, "")

    monkeypatch.setattr(forward, "supervise", recorder)
    start_one(_service(), (), steady=60)
    assert recorded[-1]["steady"] == 60
    forward_all([_service()], ())
    assert recorded[-1]["steady"] is None


def test_the_cli_passes_the_setting_to_the_supervisor(registry, monkeypatch):
    """Fails if `portdeck forward` or `portdeck up` does not pass the setting to forward_all."""
    recorded: list[dict] = []

    def recorder(services, context_deny, **kwargs):
        recorded.append(kwargs)
        return ()

    monkeypatch.setattr(cli, "forward_all", recorder)
    _run_cli(["forward"])
    assert recorded[-1]["steady"] == DEFAULT_STEADY
    monkeypatch.setenv("PORTDECK_FORWARD_STEADY_SECONDS", "90")
    _run_cli(["forward"])
    assert recorded[-1]["steady"] == 90
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: None)
    _run_cli(["up"])
    assert recorded[-1]["steady"] == 90


def test_the_final_rows_do_not_change(registry, monkeypatch, capsys):
    """Fails if the setting changes the final rows of `portdeck forward`."""
    baseline = [
        "demo-orders\tneeds-login\t1\terror: You must be logged in to the server (Unauthorized)",
        "sample-billing\tneeds-login\t1\terror: You must be logged in to the server (Unauthorized)",
    ]
    _run_cli(["forward"])
    assert capsys.readouterr().out.splitlines() == baseline
    monkeypatch.setenv("PORTDECK_FORWARD_STEADY_SECONDS", "60")
    _run_cli(["forward"])
    assert capsys.readouterr().out.splitlines() == baseline


def test_the_docs_state_the_setting():
    """Fails if docs/DESIGN.md or docs/SETUP.md stops stating the steady setting."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert "`PORTDECK_FORWARD_STEADY_SECONDS`" in section
    assert "counted from when `kubectl` reports forwarding" in section
    assert "A forward that never reported forwarding never earns a reset" in section
    assert "Blank or unset is the default and means 60 seconds" in section
    assert "`PORTDECK_FORWARD_STEADY_SECONDS`" in (ROOT / "docs" / "SETUP.md").read_text()
