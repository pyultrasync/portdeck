import json
import os
import stat
import threading
from pathlib import Path

import pytest

from portdeck import claim, cli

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


def test_forward_holder_records_pid_and_no_port(services, kubectl, monkeypatch, capsys):
    """Fails if a running `forward` does not record its pid alone, owner-only, in the holder."""
    seen = {}

    def fake(*args, **kwargs):
        path = claim.holder_path(services)
        seen["holder"] = json.loads(path.read_text())
        seen["mode"] = stat.S_IMODE(path.stat().st_mode)
        seen["bytes"] = path.read_bytes()
        capsys.readouterr()
        seen["code"] = _code(["forward"])
        seen["err"] = capsys.readouterr().err
        seen["after"] = path.read_bytes()
        return []

    monkeypatch.setattr(cli, "forward_all", fake)
    assert _code(["forward"]) == 0
    assert seen["holder"] == {"pid": os.getpid()}
    assert seen["mode"] == 0o600
    assert seen["code"] == 2
    expected = "portdeck: " + claim.HELD_BY.format(services=services, pid=os.getpid())
    assert seen["err"].splitlines()[-1] == expected
    assert seen["after"] == seen["bytes"]
    assert not claim.holder_path(services).exists()


def test_up_holder_records_pid_and_listening_port(services, kubectl, monkeypatch, capsys):
    """Fails if a running `up` does not record its pid and dashboard port, replacing a stale one."""
    claim.holder_path(services).write_text('{"pid": 4242, "port": 9200}\n')
    seen = {}

    def runner(app, host, port):
        _join_worker()
        seen["port"] = port
        seen["holder"] = json.loads(claim.holder_path(services).read_text())
        capsys.readouterr()
        seen["codes"] = [_code(["forward"]), _code(["up"])]
        seen["err"] = capsys.readouterr().err

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _code(["up"]) == 0
    assert seen["holder"] == {"pid": os.getpid(), "port": seen["port"]}
    assert seen["port"] == 9123
    assert seen["codes"] == [2, 2]
    line = claim.HELD_BY_DASHBOARD.format(services=services, pid=os.getpid(), port=9123)
    assert seen["err"] == (_open_contexts() + f"portdeck: {line}\n") * 2
    assert not claim.holder_path(services).exists()
    assert not claim.claim_path(services).exists()


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "{broken\n",
        "[1, 2]\n",
        '{"pid": true}',
        '{"pid": 1}',
        '{"pid": "4242"}',
        '{"port": 9123}',
        '{"pid": 4242, "port": "9123"}',
        '{"pid": 4242, "port": 0}',
        '{"pid": 4242, "port": 70000}',
        '{"pid": 4242, "port": true}',
    ],
)
def test_old_or_malformed_holder_gives_the_existing_line(services, kubectl, capsys, content):
    """Fails if a missing, old or malformed holder record changes or breaks the refusal line."""
    old = json.dumps({"pid": 4242, "argv": ["kubectl", "x"]}) + "\n"
    claim.claim_path(services).write_text(old)
    if content is not None:
        claim.holder_path(services).write_text(content)
    held = claim.take(services)
    try:
        assert _code(["forward"]) == 2
        err = capsys.readouterr().err
        assert err.splitlines()[-1] == "portdeck: " + claim.HELD.format(services=services)
        assert kubectl.calls == []
    finally:
        claim.release(held)


@pytest.mark.parametrize(
    ("content", "port"),
    [
        ('{"pid": 4242}\n', None),
        ('{"pid": 4242, "port": null}\n', None),
        ('{"pid": 4242, "port": 9200}\n', 9200),
    ],
)
def test_take_names_a_recorded_holder(services, content, port):
    """Fails if a refused take does not name the recorded holder's pid and dashboard port."""
    if port is None:
        expected = claim.HELD_BY.format(services=services, pid=4242)
    else:
        expected = claim.HELD_BY_DASHBOARD.format(services=services, pid=4242, port=port)
    claim.holder_path(services).write_text(content)
    held = claim.take(services)
    try:
        with pytest.raises(claim.ClaimError) as caught:
            claim.take(services)
        assert str(caught.value) == expected
    finally:
        claim.release(held)


def test_a_symlinked_holder_is_not_followed(services, tmp_path):
    """Fails if a symlinked holder file is read for the refusal or written through by mark."""
    target = tmp_path / "target"
    target.write_text('{"pid": 4242}')
    claim.holder_path(services).symlink_to(target)
    held = claim.take(services)
    try:
        with pytest.raises(claim.ClaimError) as caught:
            claim.take(services)
        assert str(caught.value) == claim.HELD.format(services=services)
        claim.mark(services, 9123)
        assert target.read_text() == '{"pid": 4242}'
    finally:
        claim.release(held)


def test_a_fifo_holder_is_not_followed(services):
    """Fails if a FIFO holder file hangs a refused take or changes its refusal line."""
    os.mkfifo(claim.holder_path(services))
    held = claim.take(services)
    try:
        with pytest.raises(claim.ClaimError) as caught:
            claim.take(services)
        assert str(caught.value) == claim.HELD.format(services=services)
    finally:
        claim.release(held)


def test_mark_and_unmark(services):
    """Fails if mark does not write an owner-only pid record or unmark does not remove it."""
    previous = os.umask(0)
    try:
        path = claim.holder_path(services)
        claim.mark(services, None)
        assert json.loads(path.read_text()) == {"pid": os.getpid()}
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        claim.mark(services, 9123)
        assert json.loads(path.read_text()) == {"pid": os.getpid(), "port": 9123}
        claim.unmark(services)
        assert not path.exists()
        claim.unmark(services)
    finally:
        os.umask(previous)


def test_no_holder_file_from_serve_or_a_refused_dashboard_port(
    services, kubectl, port_check, monkeypatch
):
    """Fails if `serve` or an `up` refused for its dashboard port leaves a holder file."""
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: None)
    assert _code(["serve"]) == 0
    assert not claim.holder_path(services).exists()
    port_check.taken.add(9123)
    port_check.holder(9123, None)
    assert _code(["up"]) == 2
    assert not claim.holder_path(services).exists()


def test_design_states_the_holder_file():
    """Fails if DESIGN.md does not describe the holder file and the refusal naming its pid."""
    path = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    text = " ".join(path.read_text().split())
    assert "file named `.<name>.holder`" in text
    assert "names the holder's process id in its refusal line" in text
