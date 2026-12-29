"""The claim file is removed on a clean exit, kept after a kill, and never held twice across an unlink."""

import fcntl
import json
import os
import types
from pathlib import Path

import pytest

from portdeck import claim, cli, forward
from portdeck.forward import kill_argv, ps_argv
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


def _code(argv: list[str]) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _shim(monkeypatch, before) -> None:
    """Replaces claim's fcntl attribute so `before(fd)` runs just ahead of each real flock."""
    monkeypatch.setattr(
        claim,
        "fcntl",
        types.SimpleNamespace(
            LOCK_EX=fcntl.LOCK_EX,
            LOCK_NB=fcntl.LOCK_NB,
            flock=lambda fd, op: (before(fd), fcntl.flock(fd, op))[1],
        ),
    )


def test_up_removes_the_claim_file_after_every_forward_ended(services, kubectl, monkeypatch):
    """Fails if up removes the claim file before every forward ended, or leaves it behind."""
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    kubectl.respond_live("svc/sample-billing", ["Forwarding from 127.0.0.1:18081 -> 8000"])

    def run_server(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", run_server)
    real = claim.remove
    seen = []

    def spy(services_path, fd):
        try:
            other = claim.take(services_path)
        except claim.ClaimError:
            refused = True
        else:
            claim.release(other)
            refused = False
        seen.append(
            (
                claim.recorded(fd),
                [p.poll() for p in kubectl.processes],
                claim.holder_path(services_path).exists(),
                refused,
            )
        )
        real(services_path, fd)

    monkeypatch.setattr(claim, "remove", spy)
    assert _code(["up"]) == 0
    assert len(seen) == 1
    recorded, polls, holder_exists, refused = seen[0]
    assert recorded == []
    assert len(polls) == 2
    assert all(poll is not None for poll in polls)
    assert not holder_exists
    assert refused
    assert not claim.claim_path(services).exists()
    assert not claim.holder_path(services).exists()
    claim.release(claim.take(services))


def test_forward_removes_the_claim_file_on_a_clean_end(services, kubectl):
    """Fails if forward leaves the claim file behind after every forward ended."""
    assert _code(["forward"]) == 1
    assert not claim.claim_path(services).exists()


def test_forward_removes_the_claim_file_when_interrupted(services, monkeypatch):
    """Fails if an interrupted forward leaves the claim file behind."""

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "forward_all", interrupted)
    assert _code(["forward"]) == 130
    assert not claim.claim_path(services).exists()


def test_a_record_naming_a_forward_keeps_the_file(services):
    """Fails if remove unlinks a claim file that still records a forward."""
    fd = claim.take(services)
    claim.record(fd, [(4242, RECORDED)])
    claim.remove(services, fd)
    claim.release(fd)
    path = claim.claim_path(services)
    assert path.exists()
    assert json.loads(path.read_text())["pid"] == 4242


def test_a_killed_run_leaves_the_file_and_the_next_up_ends_its_leftovers(
    services, kubectl, os_commands, monkeypatch
):
    """Fails if a killed run's claim file is lost or the next up does not end and remove it."""
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    kubectl.respond_live("svc/sample-billing", ["Forwarding from 127.0.0.1:18081 -> 8000"])

    def run_server(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)

    monkeypatch.setattr(cli, "_run_server", run_server)
    fd = claim.take(services)
    claim.record(fd, [(4242, RECORDED)])
    os.close(fd)
    path = claim.claim_path(services)
    assert path.exists()
    os_commands.answer(ps_argv(4242), (0, " ".join(RECORDED) + "\n"))
    os_commands.answer(kill_argv(4242), (0, ""))
    assert _code(["up"]) == 0
    assert os_commands.calls == [ps_argv(4242), kill_argv(4242)]
    assert not path.exists()


def test_an_opener_of_the_unlinked_file_retries_onto_the_current_one(services, monkeypatch):
    """Fails if a run that locked an unlinked claim file keeps it instead of the current one."""
    path = claim.claim_path(services)
    a = claim.take(services)
    pin = os.open(path, os.O_RDONLY)
    b = None
    try:
        old = os.fstat(pin).st_ino
        ran = []

        def before(fd):
            if ran:
                return
            ran.append(fd)
            claim.remove(services, a)
            claim.release(a)

        _shim(monkeypatch, before)
        b = claim.take(services)
        assert os.fstat(b).st_ino == os.stat(path).st_ino
        assert os.stat(path).st_ino != old
        assert os.fstat(b).st_nlink >= 1
        monkeypatch.setattr(claim, "fcntl", fcntl)
        with pytest.raises(claim.ClaimError):
            claim.take(services)
    finally:
        os.close(pin)
        if b is not None:
            claim.release(b)


def test_an_opener_of_the_unlinked_file_is_refused_when_another_run_holds_the_new_one(
    services, monkeypatch
):
    """Fails if two runs hold the claim at once after the claim file was unlinked and recreated."""
    path = claim.claim_path(services)
    a = claim.take(services)
    ran = []
    held = {}

    def before(fd):
        if ran:
            return
        ran.append(fd)
        claim.remove(services, a)
        claim.release(a)
        held["c"] = claim.take(services)

    _shim(monkeypatch, before)
    with pytest.raises(claim.ClaimError) as caught:
        claim.take(services)
    c = held["c"]
    try:
        assert str(caught.value) == claim.HELD.format(services=services)
        assert os.fstat(c).st_ino == os.stat(path).st_ino
    finally:
        claim.release(c)


def test_take_gives_up_after_bounded_attempts(services, monkeypatch):
    """Fails if take retries without bound or does not name the replaced claim file."""
    path = claim.claim_path(services)
    calls = []

    def before(fd):
        calls.append(fd)
        os.unlink(path)

    _shim(monkeypatch, before)
    with pytest.raises(claim.ClaimError) as caught:
        claim.take(services)
    assert str(caught.value) == claim.REPLACED.format(services=services)
    assert len(calls) == claim.TAKE_ATTEMPTS
    assert not path.exists()


def test_design_states_the_removal():
    """Fails if docs/DESIGN.md does not state the removal and the bounded retry."""
    root = Path(__file__).resolve().parents[1]
    text = " ".join((root / "docs" / "DESIGN.md").read_text().split())
    assert "removes the claim file while it still holds the claim" in text
    assert f"at most {claim.TAKE_ATTEMPTS} times" in text
