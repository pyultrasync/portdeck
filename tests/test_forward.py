"""`portdeck forward`: the supervisor, through the one kubectl fake in tests/conftest.py."""

import ast
import functools
import signal
import threading
from concurrent import futures
from pathlib import Path

import pytest

from portdeck import cli, ports
from portdeck.forward import (
    FIRST_WAIT,
    KIND_REASONS,
    LIVE_REASONS,
    LIVE_STATES,
    MAX_ATTEMPTS,
    REASON_DENIED,
    REASON_EXITED,
    REASON_FORWARDING,
    REASON_LAUNCHING,
    REASON_LOGIN_EXPIRED,
    REASON_NOT_RUNNING,
    REASON_PORT_TAKEN,
    REASON_STOPPED,
    REASON_UNREACHABLE,
    REASON_UNSTARTABLE,
    STATES,
    STOP_GRACE,
    WAIT_CAP,
    WAKE_EVERY,
    LiveState,
    Stop,
    _classify,
    forward_all,
    kubectl_argv,
    supervise,
    wait_before,
)
from portdeck.registry import Service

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

REFUSED = (
    "The connection to the server 127.0.0.1:6443 was refused - "
    "did you specify the right host or port?"
)


def _service(name="demo-orders", context="demo-cluster", local=18080, remote=8080) -> Service:
    return Service(
        name=name,
        context=context,
        namespace="demo",
        target=f"svc/{name}",
        remote_port=remote,
        local_port=local,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """Writes the invented two-service file and clears any deny-list."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    return path


def _run_cli(argv) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def test_forward_is_a_registered_command():
    """Fails if `portdeck forward` stops being accepted by the parser."""
    assert cli._build_parser().parse_args(["forward"]).command == "forward"


def test_forward_starts_one_port_forward_per_service_on_its_local_port(registry, kubectl):
    """Fails if `portdeck forward` does not start exactly one forward per service."""
    assert _run_cli(["forward"]) == 1
    calls = sorted(kubectl.calls)
    assert len(calls) == 2
    assert [argv[-1] for argv in calls] == ["18080:8080", "18081:8000"]


def test_every_kubectl_call_names_its_context(registry, kubectl):
    """Fails if any kubectl argv omits --context or does not bind 127.0.0.1."""
    _run_cli(["forward"])
    assert kubectl.calls
    for argv in kubectl.calls:
        assert argv[0] == "kubectl"
        assert argv[1:3] == ["--context", "demo-cluster"]
        at = argv.index("--address")
        assert argv[at + 1] == "127.0.0.1"


def test_a_denied_context_is_refused_before_any_kubectl_call(
    registry, kubectl, monkeypatch, capsys
):
    """Fails if a context matching the deny-list reaches kubectl or is not reported denied."""
    (outcome,) = forward_all([_service(context="prod-east")], ("prod-*",))
    assert outcome.state == "denied" and outcome.attempts == 0
    assert "'prod-*'" in outcome.detail
    assert kubectl.calls == []

    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "demo-*")
    assert _run_cli(["forward"]) == 1
    rows = capsys.readouterr().out.splitlines()
    assert len(rows) == 2 and all("\tdenied\t0\t" in row for row in rows)
    assert kubectl.calls == []


def test_unreachable_cluster_is_retried_with_bounded_backoff(kubectl):
    """Fails if a refused connection is not retried up to the cap with the doubling waits."""
    service = _service()
    kubectl.respond(service.target, *[([REFUSED], 1)] * 5)
    waits = []
    outcome = supervise(service, sleep=waits.append)
    assert outcome.state == "failed" and outcome.attempts == 5
    assert len(kubectl.calls) == 5
    assert waits == [1, 2, 4, 8]


def test_a_forward_that_exits_after_running_is_restarted(kubectl):
    """Fails if a forward that ran and then exited is not reported running and restarted."""
    service = _service()
    kubectl.respond(
        service.target,
        (["Forwarding from 127.0.0.1:18080 -> 8080", "Handling connection for 18080"], 1),
        (["error: You must be logged in to the server (Unauthorized)"], 1),
    )
    waits, lines = [], []
    outcome = supervise(service, sleep=waits.append, report=lines.append)
    assert any("running on 127.0.0.1:18080" in line for line in lines)
    assert len(kubectl.calls) == 2
    assert waits == [1]
    assert outcome.state == "needs-login"


def test_an_expired_login_is_needs_login_after_one_attempt(kubectl):
    """Fails if an expired login is retried instead of stopping at needs-login."""
    service = _service()
    expired = (
        "error: You must be logged in to the server "
        "(the server has asked for the client to provide credentials)"
    )
    kubectl.respond(service.target, ([expired], 1))
    waits = []
    outcome = supervise(service, sleep=waits.append)
    assert outcome.state == "needs-login" and outcome.attempts == 1
    assert len(kubectl.calls) == 1
    assert waits == []


def test_an_unrecognised_failure_fails_with_final_output_after_the_cap(kubectl):
    """Fails if unrecognised output is not retried to the cap and reported with its last output."""
    service = _service()
    kubectl.respond(service.target, *[([f"error: weird {i}"], 1) for i in range(5)])
    waits = []
    outcome = supervise(service, sleep=waits.append)
    assert outcome.state == "failed" and outcome.attempts == 5
    assert outcome.detail == "error: weird 4"
    assert waits == [1, 2, 4, 8]


@pytest.mark.parametrize(
    ("entry", "detail"),
    [
        (([], 1), ""),
    ],
)
def test_degenerate_failures_are_never_running(kubectl, entry, detail):
    """Fails if a missing kubectl, no permission or empty output is ever read as running."""
    service = _service()
    kubectl.respond(service.target, *[entry] * 5)
    lines = []
    outcome = supervise(service, sleep=lambda _: None, report=lines.append)
    assert outcome.state == "failed" and outcome.attempts == 5
    assert outcome.detail == detail
    assert not any("running" in line for line in lines)


def test_waits_double_and_are_capped():
    """Fails if the backoff stops doubling from 1 s or is not capped at 30 s."""
    assert [wait_before(n) for n in range(1, 8)] == [1, 2, 4, 8, 16, 30, 30]


def test_a_set_stop_makes_no_kubectl_call(kubectl):
    """Fails if a supervisor told to stop still starts kubectl."""
    stop = threading.Event()
    stop.set()
    outcome = supervise(_service(), stop=stop)
    assert outcome.state == "stopped" and outcome.attempts == 0
    assert kubectl.calls == []


FORWARDING_18080 = "Forwarding from 127.0.0.1:18080 -> 8080"
FORWARDING_18081 = "Forwarding from 127.0.0.1:18081 -> 8000"
INTERRUPTED_ERR_LINES = [
    "portdeck: demo-orders: running on 127.0.0.1:18080",
    "portdeck: sample-billing: running on 127.0.0.1:18081",
]
INTERRUPTED_LAST_LINE = "portdeck: forward stopped"
INTERRUPTED_EXIT = 130


def _supervise_in_thread(service, stop, lines):
    results = []
    thread = threading.Thread(
        target=lambda: results.append(supervise(service, stop=stop, report=lines.append)),
        daemon=True,
    )
    thread.start()
    return thread, results


def test_stop_ends_a_running_forward_promptly(kubectl):
    """Fails if setting the stop leaves a running port-forward child alive."""
    service = _service()
    kubectl.respond_live(service.target, [FORWARDING_18080])
    stop, lines = Stop(), []
    thread, results = _supervise_in_thread(service, stop, lines)
    assert kubectl.idle.acquire(timeout=5)
    assert any("running on 127.0.0.1:18080" in line for line in lines)
    assert kubectl.processes[0].poll() is None
    stop.set()
    assert kubectl.processes[0].returncode == -15
    assert kubectl.processes[0].signals == ["terminate"]
    thread.join(5)
    assert not thread.is_alive()
    (outcome,) = results
    assert outcome.state == "stopped" and outcome.detail == "stopped"
    assert len(kubectl.calls) == 1


def test_a_child_ignoring_terminate_is_killed_and_reported(kubectl):
    """Fails if a child that ignores terminate is not killed after the grace and reported."""
    service = _service()
    kubectl.respond_live(service.target, [FORWARDING_18080], ignores_terminate=True)
    stop, lines = Stop(), []
    thread, results = _supervise_in_thread(service, stop, lines)
    assert kubectl.idle.acquire(timeout=5)
    stop.set()
    assert kubectl.processes[0].signals == ["terminate", "kill"]
    assert kubectl.processes[0].returncode == -9
    assert f"demo-orders: did not end within {STOP_GRACE} s of terminate; killing" in lines
    thread.join(5)
    assert not thread.is_alive()
    assert [o.detail for o in results] == ["stopped"]


def test_stop_with_no_or_exited_children_is_quiet(kubectl):
    """Fails if stopping with no child or an already exited child signals or reports anything."""
    empty = Stop()
    empty.set()
    empty.set()
    lines = []
    exited = kubectl.start(kubectl_argv(_service()))
    stop = Stop()
    stop.track(exited, "demo-orders", lines.append)
    stop.set()
    assert exited.signals == [] and lines == []
    late = kubectl.start(kubectl_argv(_service()))
    stop.track(late, "demo-orders", lines.append)
    assert late.signals == [] and lines == []


def _assert_interrupted_as_today(kubectl, capsys, code):
    cap = capsys.readouterr()
    assert code == INTERRUPTED_EXIT
    assert cap.out == ""
    assert cap.err.endswith("\n")
    lines = cap.err.splitlines()
    assert lines[-1] == INTERRUPTED_LAST_LINE
    assert lines[0] == f"portdeck: {cli.NO_CONTEXT_REFUSED}"
    assert sorted(lines[1:-1]) == sorted(INTERRUPTED_ERR_LINES)
    assert len(kubectl.processes) == 2
    for process in kubectl.processes:
        assert process.signals == ["terminate"] and process.returncode == -15


def test_an_interrupt_inside_the_wait_ends_every_child_as_today(
    registry, kubectl, monkeypatch, capsys
):
    """Fails if a SIGINT raised while `portdeck forward` waits leaves a child running or changes what it prints or returns."""
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    kubectl.respond_live("svc/demo-orders", [FORWARDING_18080])
    kubectl.respond_live("svc/sample-billing", [FORWARDING_18081])
    timeouts = []

    def interrupting_wait(fs, timeout):
        timeouts.append(timeout)
        assert threading.current_thread() is threading.main_thread()
        assert kubectl.idle.acquire(timeout=5) and kubectl.idle.acquire(timeout=5)
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
        raise AssertionError("SIGINT did not interrupt the wait")

    monkeypatch.setattr(cli, "forward_all", functools.partial(forward_all, wait=interrupting_wait))
    code = _run_cli(["forward"])
    assert timeouts == [WAKE_EVERY]
    _assert_interrupted_as_today(kubectl, capsys, code)


def test_an_interrupt_pending_when_the_wait_begins_is_raised_at_the_next_wake(
    registry, kubectl, monkeypatch, capsys
):
    """Fails if a SIGINT already pending when the wait begins is lost, the window an untimed wait missed."""
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    kubectl.respond_live("svc/demo-orders", [FORWARDING_18080])
    kubectl.respond_live("svc/sample-billing", [FORWARDING_18081])
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    timeouts = []

    def wait_twice(fs, timeout):
        timeouts.append(timeout)
        if len(timeouts) == 1:
            assert kubectl.idle.acquire(timeout=5) and kubectl.idle.acquire(timeout=5)
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
            assert signal.SIGINT in signal.sigpending()
            return futures._base.DoneAndNotDoneFutures(set(), set(fs))
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})
        raise AssertionError("the pending SIGINT was not raised when the wait woke")

    monkeypatch.setattr(cli, "forward_all", functools.partial(forward_all, wait=wait_twice))
    try:
        code = _run_cli(["forward"])
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)
    assert timeouts == [WAKE_EVERY, WAKE_EVERY]
    assert signal.SIGINT not in signal.sigpending()
    _assert_interrupted_as_today(kubectl, capsys, code)


@pytest.mark.parametrize("argv", [[], ["settings"], ["services"], ["serve"], ["--version"]])
def test_no_other_command_starts_kubectl(registry, kubectl, monkeypatch, argv):
    """Fails if any command other than `forward` reaches kubectl."""
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: None)
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert kubectl.calls == []


def _imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def test_only_the_cli_imports_forward_and_only_forward_imports_subprocess():
    """Fails if a second module reaches the supervisor or starts a process."""
    modules = {p.name: _imports(p) for p in (ROOT / "src" / "portdeck").glob("*.py")}
    assert {n for n, names in modules.items() if "portdeck.forward" in names} == {"cli.py"}
    assert {n for n, names in modules.items() if "subprocess" in names} == {"forward.py"}


def test_forward_with_no_services_file_exits_2_with_one_line(
    tmp_path, kubectl, monkeypatch, capsys
):
    """Fails if `portdeck forward` with a missing services file starts or raises a traceback."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "absent.toml"))
    assert _run_cli(["forward"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("portdeck: services file not found: ")
    assert err.count("\n") == 1
    assert kubectl.calls == []


def _phrase(items: list[str]) -> str:
    return ", ".join(items[:-1]) + " and " + items[-1]


def test_design_states_the_backoff_and_states():
    """Fails if docs/DESIGN.md and the supervisor's constants disagree."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    waits = [str(wait_before(n)) for n in range(1, MAX_ATTEMPTS)]
    assert f"at most {MAX_ATTEMPTS} attempts" in section
    assert f"starts at {FIRST_WAIT} s" in section
    assert f"capped at {WAIT_CAP} s" in section
    assert f"{_phrase(waits)} s" in section
    assert "The report states are exactly " + _phrase([f"`{s}`" for s in STATES]) in section


def test_design_states_the_stop_guarantee():
    """Fails if docs/DESIGN.md stops stating how a stop ends the forwards, or its grace."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert f"waits at most {STOP_GRACE} s for it to exit, then kills it" in section
    assert (
        "`portdeck forward` uses the same stop when it is interrupted, so it ends all of its "
        "forwards" in section
    )


def test_the_forward_wait_is_bounded_and_documented():
    """Fails if the forward wait can block without bound or docs/DESIGN.md stops stating its bound."""
    assert isinstance(WAKE_EVERY, float) and 0 < WAKE_EVERY <= 1
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert (
        f"wakes at least every {WAKE_EVERY:g} s, so an interrupt that lands just before a wait "
        "begins is still seen"
    ) in section


def test_setup_documents_the_forward_command():
    """Fails if docs/SETUP.md stops naming `portdeck forward` or keeps the stale deny claim."""
    setup = (ROOT / "docs" / "SETUP.md").read_text()
    assert "uv run portdeck forward" in setup
    assert "A later change refuses" not in setup


class _Recording(Stop):
    def __init__(self):
        super().__init__()
        self.seen = []

    def mark(self, name, state, reason):
        super().mark(name, state, reason)
        self.seen.append(self.live()[name])


def _assert_clean(states, lines):
    scripted = [line.strip() for line in lines if line.strip()]
    for live in states:
        assert live.state in LIVE_STATES
        assert live.reason in LIVE_REASONS
        assert not any(line in live.state or line in live.reason for line in scripted)


def test_live_state_passes_starting_running_retrying_then_terminal(kubectl):
    """Fails if supervise skips a live state or orders them other than as they happen."""
    service = _service()
    first = [FORWARDING_18080, "error: lost connection to pod"]
    second = ["error: You must be logged in to the server (Unauthorized)"]
    kubectl.respond(service.target, (first, 1), (second, 1))
    rec = _Recording()
    snaps = []
    outcome = supervise(
        service, stop=rec, sleep=lambda _: snaps.append(rec.live()["demo-orders"])
    )
    assert rec.seen == [
        LiveState("starting", REASON_LAUNCHING),
        LiveState("running", REASON_FORWARDING),
        LiveState("retrying", REASON_EXITED),
        LiveState("starting", REASON_LAUNCHING),
        LiveState("needs-login", REASON_LOGIN_EXPIRED),
    ]
    assert snaps == [LiveState("retrying", REASON_EXITED)]
    assert outcome.state == "needs-login"
    _assert_clean(rec.seen, first + second)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([REFUSED], LiveState("failed", REASON_UNREACHABLE)),
        (["error: weird"], LiveState("failed", REASON_NOT_RUNNING)),
        ([], LiveState("failed", REASON_NOT_RUNNING)),
    ],
)
def test_each_terminal_live_state(kubectl, lines, expected):
    """Fails if a forward that never recovers ends on the wrong live state or reason."""
    service = _service()
    kubectl.respond(service.target, *[(lines, 1)] * 5)
    rec = _Recording()
    supervise(service, stop=rec, sleep=lambda _: None)
    assert rec.live()["demo-orders"] == expected
    _assert_clean(rec.seen, lines)


def test_denied_live_state_without_kubectl(kubectl):
    """Fails if a denied context gets no denied live state or reaches kubectl."""
    rec = _Recording()
    forward_all([_service(context="prod-east")], ("prod-*",), stop=rec)
    assert rec.live() == {"demo-orders": LiveState("denied", REASON_DENIED)}
    assert kubectl.calls == []


def test_stopped_live_state(kubectl):
    """Fails if a stop during a running forward does not leave the stopped live state."""
    service = _service()
    kubectl.respond_live(service.target, [FORWARDING_18080])
    rec, lines = _Recording(), []
    thread, results = _supervise_in_thread(service, rec, lines)
    assert kubectl.idle.acquire(timeout=5)
    assert rec.live()["demo-orders"] == LiveState("running", REASON_FORWARDING)
    rec.set()
    thread.join(5)
    assert not thread.is_alive()
    assert rec.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    (outcome,) = results
    assert outcome.state == "stopped" and outcome.detail == "stopped"
    _assert_clean(rec.seen, [FORWARDING_18080])


def test_stop_set_before_start_is_stopped_live(kubectl):
    """Fails if a stop set before supervise starts gives no stopped live state or calls kubectl."""
    rec = _Recording()
    rec.set()
    supervise(_service(), stop=rec)
    assert rec.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert kubectl.calls == []


def test_a_stop_during_the_last_attempt_is_reported_stopped(kubectl):
    """Fails if a stop landing in the final attempt is reported failed or changes attempts or detail."""
    service = _service()
    kubectl.respond(service.target, *[([FORWARDING_18080], 1)] * MAX_ATTEMPTS)
    stop, ran = Stop(), []

    def report(line):
        if "running on" in line:
            ran.append(line)
            if len(ran) == MAX_ATTEMPTS:
                stop.stop_one(service.name)

    outcome = supervise(service, sleep=lambda seconds: None, report=report, stop=stop)
    assert (outcome.state, outcome.attempts, outcome.detail) == ("stopped", MAX_ATTEMPTS, "")
    assert stop.live()[service.name] == LiveState("stopped", REASON_STOPPED)
    assert len(kubectl.calls) == MAX_ATTEMPTS


def test_report_states_unchanged_and_live_vocabulary_closed():
    """Fails if the report states change or a live state or reason falls outside its list."""
    assert STATES == ("running", "needs-login", "denied", "failed", "stopped", "not-answering")
    assert set(STATES) - {"running"} <= set(LIVE_STATES)
    assert "running" in LIVE_STATES
    assert set(KIND_REASONS.values()) <= set(LIVE_REASONS)
    assert len(set(LIVE_REASONS)) == len(LIVE_REASONS)


def test_live_returns_a_snapshot():
    """Fails if changing the dict that live() returns changes the stop's live state."""
    s = Stop()
    s.mark("a", "starting", REASON_LAUNCHING)
    snap = s.live()
    snap["a"] = LiveState("failed", REASON_STOPPED)
    snap["b"] = LiveState("failed", REASON_STOPPED)
    assert s.live() == {"a": LiveState("starting", REASON_LAUNCHING)}


def test_design_states_the_live_state():
    """Fails if docs/DESIGN.md stops stating the live states or where their reasons come from."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert (
        "keeps each service's live state on its stop: `starting`, `running` or `retrying`, "
        "then one of `needs-login`, `denied`, `failed` or `stopped`" in section
    )
    assert "never from `kubectl` output" in section


PLUGIN_EXIT = (
    "Unable to connect to the server: getting credentials: "
    "exec: executable example-login failed with exit code 1"
)


def test_a_credential_plugin_exit_is_needs_login_after_one_attempt(kubectl):
    """Fails if a credential plugin exit is retried instead of stopping at needs-login."""
    service = _service()
    kubectl.respond(service.target, ([PLUGIN_EXIT], 1))
    rec = _Recording()
    waits = []
    outcome = supervise(service, stop=rec, sleep=waits.append)
    assert outcome.state == "needs-login" and outcome.attempts == 1
    assert len(kubectl.calls) == 1
    assert waits == []
    assert rec.live()["demo-orders"] == LiveState("needs-login", REASON_LOGIN_EXPIRED)


def test_a_plugin_exit_after_plugin_chatter_is_needs_login(kubectl):
    """Fails if plugin output before the final plugin exit line stops it being needs-login."""
    service = _service()
    lines = ["example-login: session expired", PLUGIN_EXIT]
    kubectl.respond(service.target, (lines, 1))
    outcome = supervise(service, sleep=lambda _: None)
    assert outcome.state == "needs-login" and outcome.attempts == 1
    assert len(kubectl.calls) == 1


@pytest.mark.parametrize(
    "line",
    [
        "error: You must be logged in to the server (Unauthorized)",
        (
            "error: You must be logged in to the server "
            "(the server has asked for the client to provide credentials)"
        ),
    ],
)
def test_the_existing_login_wording_is_still_needs_login(kubectl, line):
    """Fails if the existing expired-login wording stops giving needs-login after one attempt."""
    service = _service()
    kubectl.respond(service.target, ([line], 1))
    outcome = supervise(service, sleep=lambda _: None)
    assert outcome.state == "needs-login" and outcome.attempts == 1
    assert len(kubectl.calls) == 1


@pytest.mark.parametrize(
    "line",
    [
        "Unable to connect to the server: dial tcp 127.0.0.1:6443: connect: connection refused",
        "Unable to connect to the server: EOF",
        (
            "Unable to connect to the server: getting credentials: "
            "decoding stdout: unexpected end of JSON input"
        ),
    ],
)
def test_a_connection_failure_with_the_same_opening_words_is_retried_to_the_cap(kubectl, line):
    """Fails if a connection failure sharing the plugin exit's opening words is not retried."""
    service = _service()
    kubectl.respond(service.target, *[([line], 1)] * MAX_ATTEMPTS)
    waits = []
    outcome = supervise(service, sleep=waits.append)
    assert outcome.state == "failed" and outcome.attempts == MAX_ATTEMPTS
    assert len(kubectl.calls) == MAX_ATTEMPTS
    assert waits == [wait_before(n) for n in range(1, MAX_ATTEMPTS)]


def test_design_states_a_plugin_exit_is_needs_login():
    """Fails if docs/DESIGN.md stops stating that a credential plugin exit gives needs-login."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert "A credential plugin that exits with an error gives `needs-login` the same way." in section


def test_only_ports_imports_socket():
    """Fails if a module other than ports.py can open a socket."""
    modules = {p.name: _imports(p) for p in (ROOT / "src" / "portdeck").glob("*.py")}
    assert {n for n, names in modules.items() if "socket" in names} == {"ports.py"}


def test_the_port_check_is_the_conftest_fake(port_check):
    """Fails if a test can reach the real port probe instead of the conftest fake."""
    assert ports.port_free == port_check.free


def test_design_states_the_port_check():
    """Fails if docs/DESIGN.md stops stating the port check, its reason, home or exit code."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert f"with reason `{REASON_PORT_TAKEN}`" in section
    assert "`src/portdeck/ports.py`" in section
    assert "and exits 2" in section


@pytest.mark.parametrize(
    ("entry", "detail"),
    [
        (FileNotFoundError(), "kubectl: not found on PATH"),
        (PermissionError(), "kubectl: permission denied"),
    ],
)
def test_an_unstartable_kubectl_fails_after_one_attempt_with_no_wait(kubectl, entry, detail):
    """Fails if a kubectl that cannot start is retried, waited on, reported or misreasoned."""
    service = _service()
    kubectl.respond(service.target, *[entry] * MAX_ATTEMPTS)
    rec = _Recording()
    waits = []
    lines = []
    outcome = supervise(service, stop=rec, sleep=waits.append, report=lines.append)
    assert (outcome.state, outcome.attempts, outcome.detail) == ("failed", 1, detail)
    assert len(kubectl.calls) == 1
    assert waits == []
    assert lines == []
    assert rec.seen == [
        LiveState("starting", REASON_LAUNCHING),
        LiveState("failed", REASON_UNSTARTABLE),
    ]
    _assert_clean(rec.seen, [detail])


def test_the_unstartable_reason_is_a_distinct_fixed_reason():
    """Fails if the unstartable reason is not its own member of the fixed live reasons."""
    assert REASON_UNSTARTABLE in LIVE_REASONS
    assert KIND_REASONS["unstartable"] == REASON_UNSTARTABLE
    assert REASON_UNSTARTABLE not in (REASON_NOT_RUNNING, REASON_LOGIN_EXPIRED)
    assert set(KIND_REASONS.values()) <= set(LIVE_REASONS)
    assert len(set(LIVE_REASONS)) == len(LIVE_REASONS)


def test_forward_prints_the_unstartable_cause(registry, kubectl, monkeypatch, capsys):
    """Fails if `portdeck forward` does not print the unstartable cause after one attempt."""
    monkeypatch.delenv("PORTDECK_FORWARD_STEADY_SECONDS", raising=False)
    kubectl.respond("svc/demo-orders", FileNotFoundError())
    kubectl.respond("svc/sample-billing", PermissionError())
    assert _run_cli(["forward"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "demo-orders\tfailed\t1\tkubectl: not found on PATH",
        "sample-billing\tfailed\t1\tkubectl: permission denied",
    ]
    assert len(kubectl.calls) == 2


def test_unstartable_is_exact_whole_output():
    """Fails if unstartable is detected by anything but the exact whole output before a run."""
    assert _classify("kubectl: not found on PATH", False) == "unstartable"
    assert _classify("kubectl: permission denied", False) == "unstartable"
    assert _classify("kubectl: not found on PATH", True) == "exited"
    assert _classify("error: kubectl: permission denied", False) == "other"


def test_design_states_an_unstartable_kubectl():
    """Fails if docs/DESIGN.md stops stating that an unstartable kubectl fails at once."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert (
        "A `kubectl` that cannot be started, because it is not found or permission is denied,"
        " gives `failed` after 1 attempt, with no retry and no wait"
    ) in section
    assert f"`{REASON_UNSTARTABLE}`" in section


MISSING_CONTEXT = 'error: context "demo-missing" does not exist'
# captured: kubectl v1.32.2, empty kubeconfig, --context demo-missing port-forward
MISSING_SERVICE = 'Error from server (NotFound): services "demo-orders" not found'
# same shape as tests/test_readiness.py NOT_FOUND
MISSING_NAMESPACE = 'Error from server (NotFound): namespaces "demo" not found'
MISSING_POD = 'Error from server (NotFound): pods "demo-orders-abc" not found'
MISSING_DEPLOYMENT = 'Error from server (NotFound): deployments.apps "demo-orders" not found'


@pytest.mark.parametrize(
    ("lines", "line", "reason"),
    [
        ([MISSING_CONTEXT], MISSING_CONTEXT, 'failed: context "demo-missing" does not exist'),
        ([MISSING_SERVICE], MISSING_SERVICE, 'failed: services "demo-orders" not found'),
        ([MISSING_NAMESPACE], MISSING_NAMESPACE, 'failed: namespaces "demo" not found'),
        ([MISSING_POD], MISSING_POD, 'failed: pods "demo-orders-abc" not found'),
        ([MISSING_DEPLOYMENT], MISSING_DEPLOYMENT,
         'failed: deployments.apps "demo-orders" not found'),
        (["  " + MISSING_SERVICE + "  "], MISSING_SERVICE, 'failed: services "demo-orders" not found'),
        (["E1115 10:00:00.000000 1 portforward.go:1] example chatter", MISSING_CONTEXT],
         MISSING_CONTEXT, 'failed: context "demo-missing" does not exist'),
    ],
)
def test_a_missing_context_or_resource_fails_after_one_attempt(kubectl, lines, line, reason):
    """Fails if a missing context or a not-found resource of any kind is retried, waited on or misreported."""
    service = _service()
    kubectl.respond(service.target, *[(lines, 1)] * MAX_ATTEMPTS)
    rec = _Recording()
    waits = []
    reported = []
    outcome = supervise(service, stop=rec, sleep=waits.append, report=reported.append)
    assert (outcome.state, outcome.attempts, outcome.detail) == ("failed", 1, line)
    assert len(kubectl.calls) == 1
    assert waits == []
    assert reported == [f"demo-orders: {line}; not retrying"]
    assert rec.seen == [
        LiveState("starting", REASON_LAUNCHING),
        LiveState("failed", reason),
    ]
    _assert_clean(rec.seen[:1], lines)
    assert not any(s.strip() in rec.seen[1].reason for s in lines if s.strip())


@pytest.mark.parametrize(
    "line",
    [
        'error: no context exists with the name: "demo-missing"',
        'error: context "demo-missing" does not exist yet',
        'Error from server (NotFound): services "" not found',
        'Error from server (NotFound): deployments.apps "" not found',
        'Error from server (NotFound): "demo-orders" not found',
        'Error from server (NotFound): demo pods "demo-orders-abc" not found',
        'pods "demo-orders-abc" not found',
        'not found',
    ],
)
def test_a_near_miss_is_retried_to_the_cap_as_today(kubectl, line):
    """Fails if a line close to but not exactly a missing shape stops the retries."""
    service = _service()
    kubectl.respond(service.target, *[([line], 1)] * MAX_ATTEMPTS)
    rec = _Recording()
    waits = []
    reported = []
    outcome = supervise(service, stop=rec, sleep=waits.append, report=reported.append)
    assert outcome.state == "failed"
    assert outcome.attempts == MAX_ATTEMPTS
    assert outcome.detail == line
    assert len(kubectl.calls) == MAX_ATTEMPTS
    assert waits == [wait_before(n) for n in range(1, MAX_ATTEMPTS)]
    assert not any(r.endswith("; not retrying") for r in reported)
    assert rec.live()["demo-orders"] == LiveState("failed", REASON_NOT_RUNNING)


@pytest.mark.parametrize("line", [MISSING_SERVICE, MISSING_NAMESPACE, MISSING_DEPLOYMENT])
def test_a_missing_service_after_running_is_retried(kubectl, line):
    """Fails if a not-found line after the forward ran stops the retries."""
    service = _service()
    kubectl.respond(
        service.target,
        ([FORWARDING_18080, line], 1),
        *[([REFUSED], 1)] * (MAX_ATTEMPTS - 1),
    )
    reported = []
    outcome = supervise(service, sleep=lambda _: None, report=reported.append)
    assert outcome.attempts == MAX_ATTEMPTS
    assert len(kubectl.calls) == MAX_ATTEMPTS
    assert not any(r.endswith("; not retrying") for r in reported)


def test_an_expired_login_beside_a_missing_context_is_needs_login(kubectl):
    """Fails if a missing context outranks an expired login in the same output."""
    service = _service()
    kubectl.respond(
        service.target,
        (["error: You must be logged in to the server (Unauthorized)", MISSING_CONTEXT], 1),
    )
    outcome = supervise(service, sleep=lambda _: None)
    assert outcome.state == "needs-login"
    assert outcome.attempts == 1
    assert len(kubectl.calls) == 1


def test_forward_prints_the_missing_line_once(registry, kubectl, monkeypatch, capsys):
    """Fails if `portdeck forward` does not print the missing line once after one attempt."""
    monkeypatch.delenv("PORTDECK_FORWARD_STEADY_SECONDS", raising=False)
    ctx = 'error: context "demo-cluster" does not exist'
    kubectl.respond("svc/demo-orders", ([MISSING_SERVICE], 1))
    kubectl.respond("svc/sample-billing", ([ctx], 1))
    assert _run_cli(["forward"]) == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == [
        f"demo-orders\tfailed\t1\t{MISSING_SERVICE}",
        f"sample-billing\tfailed\t1\t{ctx}",
    ]
    assert err.splitlines().count(f"portdeck: demo-orders: {MISSING_SERVICE}; not retrying") == 1
    assert err.splitlines().count(f"portdeck: sample-billing: {ctx}; not retrying") == 1
    assert len(kubectl.calls) == 2


def test_design_states_a_missing_context_or_resource_is_final():
    """Fails if docs/DESIGN.md stops stating that a missing context or not-found resource fails at once."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    section = design.split("### Kubernetes context and credentials", 1)[1]
    section = " ".join(section.split("### Data stays on the machine", 1)[0].split())
    assert (
        "A context that `kubectl` says does not exist, or any resource it says is not found"
        " (a line `Error from server (NotFound): <kind> \"<name>\" not found` with a non-empty"
        " name), gives `failed` after 1 attempt, with no retry and no wait"
    ) in section
    assert "is printed once when the forward stops" in section
    assert (
        "its live-state reason is `failed: context \"<name>\" does not exist` or"
        " `failed: <resource> \"<name>\" not found`, built only from the parsed context name"
        " or resource kind and name"
    ) in section
