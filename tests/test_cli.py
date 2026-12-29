import dataclasses
import os
import threading

import pytest

from portdeck import cli, settings
from portdeck.settings import DEFAULT_REGISTRY, Settings, load_settings


def _not_found() -> str:
    return f"portdeck: {settings.NO_FILE_LINE}\n"


def test_no_command_prints_usage_and_exits_2(capsys):
    """Fails if `portdeck` with no command raises, starts anything, or exits other than 2."""
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert caught.value.code == 2
    assert capsys.readouterr().err.startswith("usage: portdeck")


def _clear_portdeck_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)


def test_settings_prints_every_default_one_per_line(monkeypatch, capsys):
    """Fails if `portdeck settings` with no settings misses a setting or its default."""
    _clear_portdeck_env(monkeypatch)
    assert not settings.USER_FILE.exists()
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 0
    out = capsys.readouterr().out
    assert out == (
        "port: 8790\n"
        + f"registry path: {DEFAULT_REGISTRY.expanduser()}\n"
        + "context deny: (none)\npage forward: on\nforward steady: 60\n"
        + "page add service: on\ndiscovery contexts: (none)\nup defer forward: on\n"
        + "page discovery: on\n"
        + "refuse not forwarded: on\n"
        + "up end leftovers: on\n"
    )
    assert [line.split(": ", 1)[0] for line in out.splitlines()] == [
        f.name.replace("_", " ") for f in dataclasses.fields(Settings)
    ]


def test_settings_prints_every_non_default_value(monkeypatch, capsys, user_settings):
    """Fails if `portdeck settings` misses any resolved non-default value from the environment
    or the settings file."""
    _clear_portdeck_env(monkeypatch)
    monkeypatch.setenv("PORTDECK_PORT", "9002")
    monkeypatch.setenv("PORTDECK_REGISTRY", "/tmp/services.toml")
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "prod-*, *-live")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    user_settings.write_text(
        "PORTDECK_FORWARD_STEADY_SECONDS=30\n"
        "PORTDECK_PAGE_ADD_SERVICE=no\n"
        "PORTDECK_DISCOVERY_CONTEXTS=demo-cluster, sample-cluster\n"
        "PORTDECK_UP_DEFER_FORWARD=off\n"
        "PORTDECK_PAGE_DISCOVERY=false\n"
        "PORTDECK_REFUSE_NOT_FORWARDED=off\n"
        "PORTDECK_UP_END_LEFTOVERS=off\n"
    )
    resolved = settings.resolve_settings(os.environ)
    defaults = load_settings({})
    for f in dataclasses.fields(Settings):
        assert getattr(resolved, f.name) != getattr(defaults, f.name)
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 0
    assert capsys.readouterr().out == (
        "port: 9002\nregistry path: /tmp/services.toml\ncontext deny: prod-*, *-live\n"
        "page forward: off\nforward steady: 30\npage add service: off\n"
        "discovery contexts: demo-cluster, sample-cluster\nup defer forward: off\n"
        "page discovery: off\nrefuse not forwarded: off\nup end leftovers: off\n"
    )


def test_settings_prints_refuse_on_when_blank(monkeypatch, capsys):
    """Fails if `portdeck settings` stops printing on for a blank PORTDECK_REFUSE_NOT_FORWARDED."""
    _clear_portdeck_env(monkeypatch)
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "")
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 0
    assert "refuse not forwarded: on\n" in capsys.readouterr().out


def test_a_bad_setting_exits_2_with_one_line(monkeypatch, capsys):
    """Fails if an invalid setting produces a traceback instead of one stderr line."""
    monkeypatch.setenv("PORTDECK_PORT", "nope")
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith(_not_found() + "portdeck: PORTDECK_PORT ") and err.count("\n") == 2


def test_a_bad_context_deny_exits_2_with_one_line(monkeypatch, capsys):
    """Fails if an unusable context deny produces a traceback instead of one stderr line."""
    monkeypatch.delenv("PORTDECK_PORT", raising=False)
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "prod-*,,dev")
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith(_not_found() + "portdeck: PORTDECK_CONTEXT_DENY ")
    assert err.count("\n") == 2
    assert "Traceback" not in err


def test_services_lists_one_row_per_service(tmp_path, monkeypatch, capsys):
    """Fails if `portdeck services` stops printing the header, then one tab-separated row per
    service."""
    path = tmp_path / "services.toml"
    path.write_text(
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
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 0
    assert capsys.readouterr().out == (
        cli.SERVICES_HEADER + "\n"
        "demo-orders\tdev\tdemo-cluster\tdemo\tsvc/demo-orders\t18080->8080\tread-write\t"
        "allowed\n"
        "sample-billing\tstaging\tdemo-cluster\tdemo\tsvc/sample-billing\t18081->8000\tread-only\t"
        "allowed\n"
    )
    assert cli.SERVICES_HEADER == (
        "name\tenvironment\tcontext\tnamespace\ttarget\tports\taccess\tdeny"
    )


def test_services_marks_exactly_the_denied_contexts(tmp_path, monkeypatch, capsys):
    """Fails if `portdeck services` does not print the header first, or marks a row whose context
    the deny list allows, or leaves a denied row unmarked."""
    path = tmp_path / "services.toml"
    path.write_text(
        "".join(
            "[[services]]\n"
            f'name = "{name}"\n'
            f'context = "{context}"\n'
            'namespace = "demo"\n'
            f'target = "svc/{name}"\n'
            "remotePort = 8080\n"
            f"localPort = {local_port}\n"
            'openapiPath = "/openapi.json"\n'
            'environment = "dev"\n'
            f"readOnly = {read_only}\n"
            "\n"
            for name, context, local_port, read_only in (
                ("demo-orders", "demo-cluster", 18080, "false"),
                ("sample-billing", "sample-live", 18081, "true"),
                ("sample-ledger", "sample-dev", 18082, "false"),
            )
        )
    )
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "demo-*, *-live")
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == cli.SERVICES_HEADER
    assert len(lines) == 4
    rows = {line.split("\t")[0]: line.split("\t") for line in lines[1:]}
    assert all(len(row) == 8 for row in rows.values())
    assert rows["demo-orders"][7] == cli.DENIED_MARK
    assert rows["sample-billing"][7] == cli.DENIED_MARK
    assert rows["sample-billing"][6] == "read-only"
    assert rows["sample-ledger"][7] == cli.ALLOWED_MARK
    assert cli.DENIED_MARK not in rows["sample-ledger"]
    assert cli.DENIED_MARK != cli.ALLOWED_MARK


def test_services_with_no_file_exits_2_with_one_line(tmp_path, monkeypatch, capsys):
    """Fails if a missing services file produces a traceback instead of one stderr line."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    path = tmp_path / "absent.toml"
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert (
        err.startswith(f"portdeck: services file {path}\nportdeck: services file not found: ")
        and str(path) in err
    )
    assert err.count("\n") == 2 and "Traceback" not in err


def test_services_with_an_invalid_file_exits_2_with_one_line(tmp_path, monkeypatch, capsys):
    """Fails if an invalid services file produces a traceback instead of one stderr line."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    path = tmp_path / "services.toml"
    path.write_text(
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
        "localPort = 18080\n"
        'openapiPath = "/openapi.json"\n'
        'environment = "staging"\n'
        "readOnly = true\n"
    )
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    with pytest.raises(SystemExit) as caught:
        cli.main(["services"])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith(f"portdeck: services file {path}\nportdeck: service ")
    assert err.count("\n") == 2 and "Traceback" not in err


def test_the_console_script_points_at_main():
    """Fails if the `portdeck` command stops pointing at cli.main."""
    import tomllib
    from pathlib import Path

    pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["scripts"]["portdeck"] == "portdeck.cli:main"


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
def runs(tmp_path, monkeypatch):
    """Writes the invented services file and replaces the server runner with a recorder."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append((app, host, port)))
    return recorded


def test_serve_runs_the_app_on_loopback_at_the_port(runs, monkeypatch):
    """Fails if `portdeck serve` does not run one Starlette app on 127.0.0.1:PORTDECK_PORT."""
    from starlette.applications import Starlette

    monkeypatch.setenv("PORTDECK_PORT", "9123")
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    assert len(runs) == 1
    app, host, port = runs[0]
    assert host == "127.0.0.1" and port == 9123 and isinstance(app, Starlette)


def test_serve_ignores_any_host_from_env_or_flags(runs, monkeypatch):
    """Fails if an environment variable or a flag can change the bind host."""
    monkeypatch.setenv("PORTDECK_HOST", "0.0.0.0")
    monkeypatch.setenv("HOST", "0.0.0.0")
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    assert [host for _, host, _ in runs] == ["127.0.0.1"]
    with pytest.raises(SystemExit) as caught:
        cli._build_parser().parse_args(["serve", "--host", "0.0.0.0"])
    assert caught.value.code == 2


@pytest.mark.parametrize("argv", [[], ["settings"], ["services"], ["--version"]])
def test_no_other_command_starts_a_server(runs, argv):
    """Fails if any command other than `serve` reaches the server runner."""
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert runs == []


def test_serve_with_no_services_file_exits_2_with_one_line(runs, tmp_path, monkeypatch, capsys):
    """Fails if `portdeck serve` with a missing services file starts or raises a traceback."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "absent.toml"))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("portdeck: services file not found: ")
    assert err.count("\n") == 1
    assert runs == []


def test_serve_is_listed_in_help():
    """Fails if `portdeck --help` stops naming the serve command."""
    assert "serve" in cli._build_parser().format_help()


def test_serve_never_prints_or_logs_the_token(runs, monkeypatch, capsys, caplog):
    """Fails if the token handed out in the page reaches stdout, stderr or a log record."""
    import logging

    from starlette.testclient import TestClient

    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    with pytest.raises(SystemExit):
        cli.main(["serve"])
    app = runs[0][0]
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    captured = capsys.readouterr()
    assert token and token not in captured.out and token not in captured.err
    assert [r for r in caplog.records if token in r.getMessage()] == []


ADDRESS_9123 = "portdeck: dashboard at http://127.0.0.1:9123/\n"
NEEDS_LOGIN_DETAIL = "error: You must be logged in to the server (Unauthorized)"


def _run_up() -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    return caught.value.code


def _both_live(kubectl) -> None:
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    kubectl.respond_live("svc/sample-billing", ["Forwarding from 127.0.0.1:18081 -> 8000"])


def test_up_is_listed_in_help_and_its_help_exits_0():
    """Fails if `portdeck --help` stops naming up, or `portdeck up --help` does not exit 0."""
    assert "up" in cli._build_parser().format_help()
    with pytest.raises(SystemExit) as caught:
        cli.main(["up", "--help"])
    assert caught.value.code == 0


def test_up_starts_one_forward_per_service_and_the_server_once(runs, kubectl, monkeypatch):
    """Fails if `portdeck up` does not run one forward per service and one loopback server."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    _both_live(kubectl)
    recorded = []

    def runner(app, host, port):
        recorded.append((app, host, port))
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert len(recorded) == 1
    _, host, port = recorded[0]
    assert host == "127.0.0.1" and port == 9123
    assert sorted(argv[-2] for argv in kubectl.calls) == ["svc/demo-orders", "svc/sample-billing"]
    assert all("--context" in argv for argv in kubectl.calls)
    assert all(process.returncode is not None for process in kubectl.processes)


def test_up_prints_the_dashboard_address_before_it_blocks(runs, kubectl, monkeypatch, capsys):
    """Fails if `portdeck up` does not print the dashboard address before serving."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    _both_live(kubectl)
    seen = []

    def runner(app, host, port):
        seen.append(capsys.readouterr().out)
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert seen == [ADDRESS_9123]


def test_up_interrupt_ends_every_forward_and_exits_cleanly(runs, kubectl, monkeypatch, capsys):
    """Fails if an interrupted `portdeck up` leaves a forward running or prints a traceback."""
    _both_live(kubectl)

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert len(kubectl.processes) == 2
    for process in kubectl.processes:
        assert process.signals == ["terminate"] and process.returncode == -15
    captured = capsys.readouterr()
    assert captured.err.endswith("portdeck: up stopped\n") and "Traceback" not in captured.err
    assert captured.out.endswith(
        "demo-orders\tstopped\t1\tstopped\nsample-billing\tstopped\t1\tstopped\n"
    )


def test_up_ends_every_forward_when_the_server_raises(runs, kubectl, monkeypatch):
    """Fails if a server that raises leaves any port-forward child running."""
    _both_live(kubectl)

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(RuntimeError):
        cli.main(["up"])
    assert len(kubectl.processes) == 2
    assert all(process.returncode is not None for process in kubectl.processes)


def test_up_ends_the_running_forward_when_another_exits_early(runs, kubectl, monkeypatch, capsys):
    """Fails if one service ending early stops up, or an interrupt leaves the other running."""
    import time

    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        for _ in range(500):
            if len(kubectl.processes) == 2:
                break
            time.sleep(0.01)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert sorted(argv[-2] for argv in kubectl.calls) == ["svc/demo-orders", "svc/sample-billing"]
    (orders,) = [process for process in kubectl.processes if process.returncode != 1]
    assert orders.signals == ["terminate"]
    assert "portdeck: up stopped" in capsys.readouterr().err
    assert all(process.returncode is not None for process in kubectl.processes)


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


def test_up_with_no_services_keeps_serving_until_interrupted(
    runs, kubectl, tmp_path, monkeypatch, capsys
):
    """Fails if `portdeck up` with no services stops serving before it is interrupted."""
    path = tmp_path / "services.toml"
    path.write_text("services = []\n")
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    served = []

    def runner(app, host, port):
        _join_worker()
        served.append(True)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert served == [True]
    assert kubectl.calls == []
    assert capsys.readouterr().err.endswith("portdeck: up stopped\n")


def test_up_whose_forwards_end_before_the_server_starts_still_stops_cleanly(
    runs, kubectl, monkeypatch, capsys
):
    """Fails if forwards that all end before the server starts break a later interrupt."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")

    def runner(app, host, port):
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    captured = capsys.readouterr()
    assert captured.out == (
        ADDRESS_9123
        + f"demo-orders\tneeds-login\t1\t{NEEDS_LOGIN_DETAIL}\n"
        + f"sample-billing\tneeds-login\t1\t{NEEDS_LOGIN_DETAIL}\n"
    )
    assert captured.err.endswith("portdeck: up stopped\n") and "Traceback" not in captured.err
    assert all(process.poll() is not None for process in kubectl.processes)


def test_up_prints_final_states_once_and_keeps_serving(runs, kubectl, monkeypatch, capsys):
    """Fails if `up` does not print the final states once before the interrupt and keep serving."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    seen = []

    def runner(app, host, port):
        _join_worker()
        seen.append(capsys.readouterr().out)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert seen == [
        ADDRESS_9123
        + f"demo-orders\tneeds-login\t1\t{NEEDS_LOGIN_DETAIL}\n"
        + f"sample-billing\tneeds-login\t1\t{NEEDS_LOGIN_DETAIL}\n"
    ]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.endswith("portdeck: up stopped\n")


def test_up_interrupt_with_running_forwards_prints_final_states(
    runs, kubectl, monkeypatch, capsys
):
    """Fails if an interrupt with running forwards does not print each one's final state."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    _both_live(kubectl)

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    for process in kubectl.processes:
        assert process.signals == ["terminate"] and process.returncode == -15
    captured = capsys.readouterr()
    assert captured.out == (
        ADDRESS_9123 + "demo-orders\tstopped\t1\tstopped\n" + "sample-billing\tstopped\t1\tstopped\n"
    )
    assert captured.err.endswith("portdeck: up stopped\n")


def test_up_interrupt_keeps_a_state_reached_before_the_stop(runs, kubectl, monkeypatch, capsys):
    """Fails if a service that needed login before the interrupt is reported stopped."""
    import time

    monkeypatch.setenv("PORTDECK_PORT", "9123")
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        for _ in range(500):
            if len(kubectl.processes) == 2:
                break
            time.sleep(0.01)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    captured = capsys.readouterr()
    assert captured.out == (
        ADDRESS_9123
        + "demo-orders\tstopped\t1\tstopped\n"
        + f"sample-billing\tneeds-login\t1\t{NEEDS_LOGIN_DETAIL}\n"
    )
    assert captured.err.endswith("portdeck: up stopped\n")


def _first_run(tmp_path, monkeypatch):
    path = tmp_path / "config" / "portdeck" / "services.toml"
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    return path


def test_up_first_run_creates_an_owner_only_empty_services_file(
    runs, kubectl, tmp_path, monkeypatch
):
    """Fails if `up` with no services file does not create an owner-only file of no services."""
    import stat

    from portdeck.registry import load_registry

    path = _first_run(tmp_path, monkeypatch)
    old = os.umask(0o022)
    try:
        monkeypatch.setattr(cli, "_run_server", lambda app, host, port: _join_worker())
        assert _run_up() == 0
    finally:
        os.umask(old)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "config").stat().st_mode) == 0o700
    assert load_registry(path) == ()
    assert kubectl.calls == []


def test_the_first_run_seed_loads_as_no_services(tmp_path):
    """Fails if the file `up` creates on first run does not load as no services."""
    from portdeck.registry import load_registry

    path = tmp_path / "services.toml"
    assert cli._create_services_file(path) is True
    assert load_registry(path) == ()


def test_the_first_run_seed_takes_one_appended_service(tmp_path):
    """Fails if a [[services]] table appended to the first-run seed does not load."""
    from portdeck.registry import Service, load_registry

    path = tmp_path / "services.toml"
    assert cli._create_services_file(path) is True
    with path.open("a", encoding="utf-8") as file:
        file.write(
            "\n[[services]]\n"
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
    assert load_registry(path) == (
        Service(
            name="demo-orders",
            context="demo-cluster",
            namespace="demo",
            target="svc/demo-orders",
            remote_port=8080,
            local_port=18080,
            openapi_path="/openapi.json",
            environment="dev",
            read_only=False,
        ),
    )


def test_the_first_run_seed_holds_no_static_list():
    """Fails if the first-run seed carries a services key that a later table would collide with."""
    assert "services = []" not in cli.EMPTY_SERVICES
    assert [
        line for line in cli.EMPTY_SERVICES.splitlines() if line.strip() and not line.startswith("#")
    ] == []


def test_up_first_run_serves_the_page(runs, kubectl, tmp_path, monkeypatch):
    """Fails if `up` stops after creating the services file instead of serving the page."""
    from starlette.testclient import TestClient

    _first_run(tmp_path, monkeypatch)
    statuses = []

    def runner(app, host, port):
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        statuses.append(client.get("/").status_code)
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert statuses == [200]
    assert kubectl.calls == []


def test_up_first_run_prints_one_line_naming_the_created_file(
    runs, kubectl, tmp_path, monkeypatch, capsys
):
    """Fails if first-run `up` does not print exactly one line naming the created file."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    path = _first_run(tmp_path, monkeypatch)
    seen = []

    def runner(app, host, port):
        _join_worker()
        seen.append(capsys.readouterr())
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    (captured,) = seen
    assert captured.out == f"portdeck: created empty services file {path}\n" + ADDRESS_9123
    assert captured.err == ""
    assert [line for line in captured.out.splitlines() if str(path) in line] == [
        f"portdeck: created empty services file {path}"
    ]


@pytest.mark.parametrize(
    "content, code",
    [(SERVICES_TOML.encode(), 0), (b"", 0), (b"services = [\n", 2)],
)
def test_up_never_touches_an_existing_services_file(
    runs, kubectl, tmp_path, monkeypatch, capsys, content, code
):
    """Fails if `up` rewrites, re-permissions or reports creating a services file that exists."""
    import stat

    path = tmp_path / "services.toml"
    path.write_bytes(content)
    path.chmod(0o644)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))

    def runner(app, host, port):
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == code
    assert path.read_bytes() == content
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    captured = capsys.readouterr()
    assert "created" not in captured.out and "created" not in captured.err


@pytest.mark.parametrize("command", ["services", "serve", "forward"])
def test_other_commands_report_a_missing_file_and_create_nothing(
    runs, kubectl, tmp_path, monkeypatch, capsys, command
):
    """Fails if a command other than `up` creates the services file or changes its report."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    path = tmp_path / "config" / "portdeck" / "services.toml"
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    assert caught.value.code == 2
    expected = f"portdeck: services file {path}\n" if command == "services" else ""
    assert capsys.readouterr().err == expected + f"portdeck: services file not found: {path}\n"
    assert not (tmp_path / "config").exists()
    assert runs == [] and kubectl.calls == []


def test_up_that_cannot_create_the_file_exits_2_with_one_line(
    runs, kubectl, tmp_path, monkeypatch, capsys
):
    """Fails if a services file `up` cannot create gives a traceback or starts anything."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    monkeypatch.setenv("PORTDECK_REGISTRY", str(blocker / "services.toml"))
    assert _run_up() == 2
    err = capsys.readouterr().err
    assert err.startswith("portdeck: cannot create services file ")
    assert err.count("\n") == 1
    assert "Traceback" not in err
    assert blocker.read_text() == "not a directory"
    assert runs == [] and kubectl.calls == []


def test_up_refuses_a_taken_dashboard_port_before_any_forward(
    runs, kubectl, port_check, monkeypatch, capsys
):
    """Fails if a taken dashboard port lets `up` start a forward or a server, or exit other than 2."""
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    port_check.taken.add(9123)
    port_check.holder(9123, None)
    assert _run_up() == 2
    captured = capsys.readouterr()
    assert captured.err == "portdeck: dashboard port 9123 on 127.0.0.1 is already in use\n"
    assert captured.out == ""
    assert kubectl.calls == [] and runs == []
    assert port_check.asked == []
    assert port_check.bound == [("127.0.0.1", 9123)]


def test_up_with_a_free_dashboard_port_checks_it_first_then_starts(
    runs, kubectl, port_check, monkeypatch
):
    """Fails if `up` does not check the dashboard port before each service port, then start."""
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    _both_live(kubectl)
    recorded = []

    def runner(app, host, port):
        recorded.append((app, host, port))
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert len(recorded) == 1
    assert port_check.bound == [("127.0.0.1", 9123), ("0.0.0.0", 9123)]
    assert sorted(port_check.asked) == [18080, 18081]
    assert sorted(argv[-2] for argv in kubectl.calls) == ["svc/demo-orders", "svc/sample-billing"]


def test_up_skips_a_service_whose_local_port_is_taken(
    runs, kubectl, port_check, monkeypatch, capsys
):
    """Fails if a taken service port starts its forward, names it twice, or stops the others."""
    port_check.taken.add(18080)
    kubectl.respond_live("svc/sample-billing", ["Forwarding from 127.0.0.1:18081 -> 8000"])

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    assert [argv[-2] for argv in kubectl.calls] == ["svc/sample-billing"]
    captured = capsys.readouterr()
    clash = "portdeck: demo-orders: local port 18080 is already in use; not started"
    assert captured.err.splitlines().count(clash) == 1
    lines = captured.out.splitlines() + captured.err.splitlines()
    assert len([line for line in lines if "demo-orders" in line and "18080" in line]) == 1
    assert "demo-orders\tfailed\t0\tlocal port already in use\n" in captured.out


def test_run_server_starts_uvicorn_with_its_access_log_and_own_headers_off(monkeypatch):
    """Fails if the one listener start does not switch off uvicorn's own access log, its own date
    header and its own server header."""
    calls = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    sentinel = object()
    cli._run_server(sentinel, "127.0.0.1", 9123)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == (sentinel,)
    assert kwargs == {
        "host": "127.0.0.1",
        "port": 9123,
        "access_log": False,
        "date_header": False,
        "server_header": False,
    }


def test_serve_writes_one_request_line_per_request(runs, monkeypatch, capsys):
    """Fails if `serve` does not write exactly one request line, without the query, per request."""
    from starlette.testclient import TestClient

    monkeypatch.setenv("PORTDECK_PORT", "9123")
    with pytest.raises(SystemExit):
        cli.main(["serve"])
    capsys.readouterr()
    app = runs[0][0]
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    client.get("/?token=secret")
    err = capsys.readouterr().err
    lines = [line for line in err.splitlines() if line.startswith("portdeck: request ")]
    assert len(lines) == 1
    assert " GET / " in lines[0]
    assert "?" not in lines[0] and "secret" not in lines[0]


def test_up_writes_one_request_line_per_request(runs, kubectl, tmp_path, monkeypatch, capsys):
    """Fails if `up` does not write exactly one request line per request."""
    from starlette.testclient import TestClient

    _first_run(tmp_path, monkeypatch)

    def runner(app, host, port):
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        client.get("/")
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run_up() == 0
    err = capsys.readouterr().err
    lines = [line for line in err.splitlines() if line.startswith("portdeck: request ")]
    assert len(lines) == 1
    assert " GET / 200 " in lines[0]
