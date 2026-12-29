import fcntl
import json
import os
import stat
import threading
from pathlib import Path

import pytest

from portdeck import claim, cli
from portdeck.forward import Stop, supervise
from portdeck.registry import Service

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


@pytest.fixture
def services(tmp_path, monkeypatch):
    """Writes the invented services file and points the settings at it."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    return path


def _code(argv: list[str]) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


def _open_contexts() -> str:
    return f"portdeck: {cli.NO_CONTEXT_REFUSED}\n"


def held_line(path: Path) -> str:
    return f"portdeck: {claim.HELD.format(services=path)}\n"


def up_held_line(path: Path) -> str:
    line = claim.HELD_BY_DASHBOARD.format(services=path, pid=os.getpid(), port=9123)
    return f"portdeck: {line}\n"


def _records(path: Path) -> set[tuple[int, tuple[str, ...]]]:
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    return {(entry["pid"], tuple(entry["argv"])) for entry in entries}


def _demo_orders() -> Service:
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


def _recorder(monkeypatch) -> list:
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(port))
    return recorded


def test_forward_refuses_a_claimed_file_with_exit_2_and_starts_nothing(services, kubectl, capsys):
    """Fails if `forward` on a claimed services file starts kubectl or exits other than 2."""
    held = claim.take(services)
    try:
        assert _code(["forward"]) == 2
        captured = capsys.readouterr()
        assert captured.err == _open_contexts() + held_line(services)
        assert captured.out == ""
        assert kubectl.calls == []
    finally:
        claim.release(held)


def test_up_refuses_a_claimed_file_after_the_page_port_check(
    services, kubectl, port_check, monkeypatch, capsys
):
    """Fails if `up` on a claimed services file serves, starts kubectl, checks a service port or
    skips the page port check."""
    recorded = _recorder(monkeypatch)
    held = claim.take(services)
    try:
        assert _code(["up"]) == 2
        captured = capsys.readouterr()
        assert captured.err == _open_contexts() + held_line(services)
        assert captured.out == ""
        assert kubectl.calls == []
        assert recorded == []
        assert port_check.asked == []
        assert port_check.bound == [("127.0.0.1", 9123), ("0.0.0.0", 9123)]
    finally:
        claim.release(held)


def test_a_second_run_inside_a_running_up_is_refused(services, kubectl, monkeypatch, capsys):
    """Fails if a `forward` or `up` started while an `up` runs on the same file is not refused."""
    inner_codes = []
    inner_err = []
    calls = []

    def runner(app, host, port):
        calls.append(port)
        if len(calls) > 1:
            return
        _join_worker()
        capsys.readouterr()
        inner_codes.append(_code(["forward"]))
        inner_codes.append(_code(["up"]))
        inner_err.append(capsys.readouterr().err)

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _code(["up"]) == 0
    assert inner_codes == [2, 2]
    assert inner_err == [(_open_contexts() + up_held_line(services)) * 2]
    assert len(kubectl.calls) == 2
    assert {argv[-2] for argv in kubectl.calls} == {"svc/demo-orders", "svc/sample-billing"}


def test_a_run_after_the_first_ended_takes_the_claim(services, kubectl):
    """Fails if a finished `forward` leaves the claim held for the next run."""
    assert _code(["forward"]) == 1
    assert _code(["forward"]) == 1
    assert len(kubectl.calls) == 4
    claim.release(claim.take(services))


def test_up_releases_the_claim_when_it_ends_or_refuses_the_port(
    services, kubectl, port_check, monkeypatch
):
    """Fails if `up` keeps the claim after it ends or after it refuses a taken dashboard port."""

    def runner(app, host, port):
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _code(["up"]) == 0
    claim.release(claim.take(services))
    port_check.taken.add(9123)
    port_check.holder(9123, None)
    assert _code(["up"]) == 2
    claim.release(claim.take(services))


def test_a_claim_file_left_by_a_crashed_run_does_not_block(services, kubectl):
    """Fails if a claim file whose holder is gone blocks the next run."""
    fd = os.open(claim.claim_path(services), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    os.close(fd)
    assert claim.claim_path(services).exists()
    assert _code(["forward"]) == 1
    assert len(kubectl.calls) == 2


def test_serve_runs_while_the_claim_is_held(services, monkeypatch):
    """Fails if `serve` is refused while an `up` or `forward` run holds the claim."""
    recorded = _recorder(monkeypatch)
    held = claim.take(services)
    try:
        assert _code(["serve"]) == 0
        assert len(recorded) == 1
    finally:
        claim.release(held)


def test_serve_neither_creates_nor_checks_the_claim(services, monkeypatch):
    """Fails if `serve` creates a claim file."""
    _recorder(monkeypatch)
    assert _code(["serve"]) == 0
    assert not claim.claim_path(services).exists()


def test_the_claim_file_is_owner_only_and_gone_after_the_run(services, kubectl):
    """Fails if the claim file is readable by others, keeps a loosened mode, or outlives a clean run."""
    previous = os.umask(0o000)
    try:
        assert _code(["forward"]) == 1
        assert not claim.claim_path(services).exists()
        claim.release(claim.take(services))
    finally:
        os.umask(previous)
    path = claim.claim_path(services)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.chmod(0o644)
    held = claim.take(services)
    try:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    finally:
        claim.release(held)


def test_two_spellings_of_one_file_share_the_claim(services, tmp_path):
    """Fails if another spelling of the same services file escapes the claim."""
    alias = tmp_path / "alias.toml"
    alias.symlink_to(services)
    held = claim.take(services)
    try:
        with pytest.raises(claim.ClaimError):
            claim.take(tmp_path / "." / "services.toml")
        with pytest.raises(claim.ClaimError):
            claim.take(alias)
    finally:
        claim.release(held)


def test_runs_on_two_different_files_do_not_block(services, tmp_path, kubectl, monkeypatch):
    """Fails if a claim on one services file blocks a run on a different one."""
    other = tmp_path / "other" / "services.toml"
    other.parent.mkdir()
    other.write_text(SERVICES_TOML)
    held = claim.take(services)
    try:
        monkeypatch.setenv("PORTDECK_REGISTRY", str(other))
        assert _code(["forward"]) == 1
        assert len(kubectl.calls) == 2
    finally:
        claim.release(held)


def test_the_claim_is_beside_the_resolved_file(services):
    """Fails if the claim file is not `.<name>.claim` beside the resolved services file."""
    assert claim.claim_path(services) == services.resolve().with_name(".services.toml.claim")


def test_a_running_up_records_each_live_forward_and_still_refuses_a_second_run(
    services, kubectl, monkeypatch, capsys
):
    """Fails if a running `up` does not record each live forward, or stops refusing a second run."""
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    kubectl.respond_live("svc/sample-billing", ["Forwarding from 127.0.0.1:18081 -> 8000"])
    path = claim.claim_path(services)
    seen = {}

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        seen["record"] = _records(path)
        pairs = zip(kubectl.processes, kubectl.calls)
        seen["expected"] = {(process.pid, tuple(argv)) for process, argv in pairs}
        seen["mode"] = stat.S_IMODE(path.stat().st_mode)
        capsys.readouterr()
        seen["codes"] = [_code(["forward"]), _code(["up"])]
        seen["err"] = capsys.readouterr().err

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _code(["up"]) == 0
    assert seen["record"] == seen["expected"]
    assert len(seen["record"]) == 2
    assert seen["mode"] == 0o600
    assert seen["codes"] == [2, 2]
    assert seen["err"] == (_open_contexts() + up_held_line(services)) * 2
    assert not path.exists()


def test_a_retry_records_the_new_process_and_drops_the_old(services, kubectl):
    """Fails if a retry leaves the ended process in the record or misses the new one."""
    fd = claim.take(services)
    try:
        kubectl.respond("svc/demo-orders", (["error: lost connection to pod"], 1))
        stop = Stop(record=lambda forwards: claim.record(fd, forwards))
        waits = []

        def sleep(seconds):
            if not waits:
                kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
            waits.append(seconds)

        worker = threading.Thread(
            target=supervise,
            args=(_demo_orders(),),
            kwargs={"sleep": sleep, "stop": stop},
            daemon=True,
        )
        worker.start()
        assert kubectl.idle.acquire(timeout=5)
        path = claim.claim_path(services)
        record = _records(path)
        new = kubectl.processes[1]
        assert record == {(new.pid, tuple(new.args))}
        assert kubectl.processes[0].pid not in {pid for pid, _ in record}
        stop.set()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert path.read_bytes() == b""
    finally:
        claim.release(fd)


def test_a_forward_that_ends_leaves_no_entry(services, kubectl):
    """Fails if a forward whose process ended is still recorded in the claim file."""
    fd = claim.take(services)
    try:
        snapshots = []
        stop = Stop(
            record=lambda forwards: (
                snapshots.append(sorted(forwards)),
                claim.record(fd, forwards),
            )
        )
        outcome = supervise(_demo_orders(), stop=stop)
        assert outcome.state == "needs-login"
        assert snapshots == [[(40001, kubectl.calls[0])], []]
        assert claim.claim_path(services).read_bytes() == b""
    finally:
        claim.release(fd)


def test_record_rewrites_in_place_under_the_held_lock(services):
    """Fails if the record is not exact sorted JSON lines rewritten in place on the held claim."""
    fd = claim.take(services)
    path = claim.claim_path(services)
    try:
        claim.record(fd, [(40002, ["kubectl", "b"]), (40001, ["kubectl", "a"])])
        assert path.read_bytes() == (
            b'{"pid": 40001, "argv": ["kubectl", "a"]}\n{"pid": 40002, "argv": ["kubectl", "b"]}\n'
        )
        claim.record(fd, [(40003, ["k"])])
        assert path.read_bytes() == b'{"pid": 40003, "argv": ["k"]}\n'
        with pytest.raises(claim.ClaimError):
            claim.take(services)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        claim.record(fd, [])
        assert path.read_bytes() == b""
    finally:
        claim.release(fd)


def test_design_and_setup_state_the_claim():
    """Fails if DESIGN.md or SETUP.md stops stating the services file claim."""
    root = Path(__file__).resolve().parents[1]
    design = " ".join((root / "docs" / "DESIGN.md").read_text().split())
    setup = " ".join((root / "docs" / "SETUP.md").read_text().split())
    assert "`src/portdeck/claim.py`" in design
    assert "`portdeck serve` neither takes nor checks the claim" in design
    assert (
        "records each live forward as one JSON line holding its process id and its full "
        "`kubectl` command"
    ) in design
    assert "One `forward` or `up` runs per services file at a time" in setup
