"""The source line naming the local settings file a command read, and the line saying no cluster
context is refused."""

import io
import os
import sys
from pathlib import Path

import pytest

from portdeck import cli, settings
from portdeck.settings import SettingsError, resolve_settings

SERVICES_TOML = """\
[[services]]
name = "demo-orders"
context = "demo-cluster"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = false
"""

URL_TOML = """\
[[services]]
name = "demo-orders"
address = "http://127.0.0.1:18080"
openapiPath = "/openapi.json"
environment = "dev"
readOnly = false
"""

REPORTING = ("settings", "services", "serve", "forward", "up")
SILENT = ()
# Commands that need an argument, so they are not run bare by the tests above.
NAMED = ("edit", "remove", "set")
EXIT = {"settings": 0, "services": 0, "serve": 0, "forward": 1, "up": 0}
SOURCE_PREFIX = "portdeck: local settings file "
OPEN_LINE = "portdeck: " + cli.NO_CONTEXT_REFUSED
# Every command that loads the services file, as it is run.
LOADING = (
    ["services"],
    ["serve"],
    ["forward"],
    ["up"],
    ["edit", "demo-orders", "environment=staging"],
    ["remove", "demo-orders"],
)


def _folder(monkeypatch, tmp_path, local):
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(services))
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "demo-*")
    if local is not None:
        settings.USER_FILE.write_text(local)
    return settings.USER_FILE


def _run(monkeypatch, argv) -> tuple[int, list[str], list[int]]:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    ports: list[int] = []

    def recorder(app, host, port):
        ports.append(port)

    monkeypatch.setattr(cli, "_run_server", recorder)
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code, stream.getvalue().splitlines(), ports


def _run_split(monkeypatch, argv) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    ports: list[int] = []

    def recorder(app, host, port):
        ports.append(port)

    monkeypatch.setattr(cli, "_run_server", recorder)
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code, out.getvalue(), err.getvalue()


def test_settings_names_the_missing_file_first(monkeypatch, tmp_path):
    """Fails if `portdeck settings` does not first say that there is no settings file."""
    _folder(monkeypatch, tmp_path, None)
    code, lines, _ = _run(monkeypatch, ["settings"])
    assert code == 0
    assert lines[0] == f"portdeck: {settings.NO_FILE_LINE}"
    assert lines[1] == "port: 8790"


def test_settings_names_the_read_file_first(monkeypatch, tmp_path):
    """Fails if `portdeck settings` does not first name the file it read, ahead of its values."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=9124\n")
    code, lines, _ = _run(monkeypatch, ["settings"])
    assert code == 0
    assert lines[0] == f"portdeck: local settings file {path} read"
    assert lines[1] == "port: 9124"


@pytest.mark.parametrize("local", [None, "PORTDECK_PORT=9124\n"])
@pytest.mark.parametrize("command", ["serve", "forward", "up"])
def test_every_starting_command_names_the_file_first(
    monkeypatch, tmp_path, kubectl, port_check, command, local
):
    """Fails if serve, forward or up does not name the file it read first and exactly once, names
    a missing one, or if printing it changes the port, the exit code or starts kubectl."""
    path = _folder(monkeypatch, tmp_path, local)
    code, lines, ports = _run(monkeypatch, [command])
    assert code == EXIT[command]
    named = [line for line in lines if line.startswith(SOURCE_PREFIX)]
    assert named == ([] if local is None else [f"portdeck: local settings file {path} read"])
    assert lines[: len(named)] == named
    assert kubectl.calls == []
    if command in ("serve", "up"):
        assert ports == ([8790] if local is None else [9124])


@pytest.mark.parametrize("text", ["PORTDECK_PORT=9124\n", "not a pair\n"], ids=["valid", "broken"])
@pytest.mark.parametrize(
    "argv", [["settings"], *LOADING, ["set", "PORTDECK_PORT=9300"]], ids=lambda argv: argv[0]
)
def test_every_command_ignores_a_folder_env(
    monkeypatch, tmp_path, kubectl, port_check, argv, text
):
    """Fails if any command reads, refuses or names a .env in the folder it runs from."""
    _folder(monkeypatch, tmp_path, None)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    (work / ".env").write_text(text)
    code, lines, ports = _run(monkeypatch, argv)
    assert code == EXIT.get(argv[0], 0)
    assert ports == ([8790] if argv[0] in ("serve", "up") else [])
    assert not any("/.env" in line for line in lines)
    if argv[0] == "settings":
        assert "port: 8790" in lines


def test_the_line_does_not_change_the_settings(monkeypatch, tmp_path):
    """Fails if resolving with a report gives different settings than resolving without one,
    or reports anything but the one read line."""
    path = _folder(
        monkeypatch, tmp_path, "PORTDECK_CONTEXT_DENY=prod-*, *-live\nPORTDECK_PORT=9124\n"
    )
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY")
    plain = resolve_settings(os.environ)
    seen: list[str] = []
    reported = resolve_settings(os.environ, report=seen.append)
    assert plain == reported
    assert reported.context_deny == ("prod-*", "*-live")
    assert seen == [f"local settings file {path} read"]


def test_services_prints_the_source_line_and_the_services_file(monkeypatch, tmp_path):
    """Fails if `portdeck services` omits the source line or the services file line on stderr,
    or changes its stdout rows."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=9124\n")
    code, out, err = _run_split(monkeypatch, ["services"])
    assert code == 0
    assert err == (
        f"portdeck: local settings file {path} read\n"
        f"portdeck: services file {tmp_path / 'services.toml'}\n"
    )
    assert out == (
        cli.SERVICES_HEADER
        + "\n"
        + "demo-orders\tdev\tdemo-cluster\tdemo\tsvc/demo-orders\t18080->8080\tread-write\t"
        + cli.DENIED_MARK
        + "\n"
    )


@pytest.mark.parametrize("command", REPORTING)
def test_a_settings_error_prints_the_source_line_first(
    monkeypatch, tmp_path, kubectl, port_check, command
):
    """Fails if a settings error prints anything but the source line followed by its one error
    line, or if the command starts kubectl or a listener."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=nope\n")
    code, lines, ports = _run(monkeypatch, [command])
    assert code == 2
    assert len(lines) == 2
    assert lines[0] == f"portdeck: local settings file {path} read"
    assert lines[1].startswith("portdeck: PORTDECK_PORT ")
    assert kubectl.calls == [] and ports == []


@pytest.mark.parametrize("services", [cli.EMPTY_SERVICES, URL_TOML], ids=["empty", "url-only"])
@pytest.mark.parametrize("argv", LOADING, ids=lambda argv: argv[0])
def test_a_first_start_with_no_kubernetes_service_is_quiet(
    monkeypatch, tmp_path, kubectl, port_check, argv, services
):
    """Fails if a command with no local settings file, an empty deny list and no Kubernetes
    service mentions the missing file or the deny list, or starts kubectl."""
    _folder(monkeypatch, tmp_path, None)
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY")
    (tmp_path / "services.toml").write_text(services)
    _, _, err = _run_split(monkeypatch, argv)
    assert settings.NO_FILE_LINE not in err
    assert "refused" not in err
    assert "PORTDECK_CONTEXT_DENY" not in err
    assert kubectl.calls == []


@pytest.mark.parametrize("argv", LOADING, ids=lambda argv: argv[0])
def test_a_kubernetes_service_and_an_empty_deny_list_give_one_plain_line(
    monkeypatch, tmp_path, kubectl, port_check, argv
):
    """Fails if a command that loads a Kubernetes service with an empty deny list does not say
    exactly once that no cluster context is refused, or mentions the missing settings file."""
    _folder(monkeypatch, tmp_path, None)
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY")
    _, _, err = _run_split(monkeypatch, argv)
    assert err.splitlines().count(OPEN_LINE) == 1
    assert settings.NO_FILE_LINE not in err


@pytest.mark.parametrize("argv", LOADING, ids=lambda argv: argv[0])
def test_no_plain_line_when_the_deny_list_is_set(
    monkeypatch, tmp_path, kubectl, port_check, argv
):
    """Fails if a command says no cluster context is refused while the deny list is set."""
    _folder(monkeypatch, tmp_path, None)
    _, _, err = _run_split(monkeypatch, argv)
    assert OPEN_LINE not in err.splitlines()


def test_settings_says_nothing_of_an_empty_deny_list(monkeypatch, tmp_path):
    """Fails if `portdeck settings` prints anything on stderr but the missing-file line when the
    deny list is empty."""
    _folder(monkeypatch, tmp_path, None)
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY")
    code, _, err = _run_split(monkeypatch, ["settings"])
    assert code == 0
    assert err == f"portdeck: {settings.NO_FILE_LINE}\n"


def test_resolve_settings_reports_before_parsing(monkeypatch, tmp_path):
    """Fails if resolve_settings does not report the source line before a parse error."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=nope\n")
    seen: list[str] = []
    with pytest.raises(SettingsError):
        resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read"]


def test_every_parser_command_is_censused():
    """Fails if a parser command is neither classed as reporting nor as silent."""
    (action,) = [
        action
        for action in cli._build_parser()._actions
        if action.__class__.__name__ == "_SubParsersAction"
    ]
    assert set(action.choices) == set(REPORTING + SILENT + NAMED)


def test_two_overridden_file_values_are_counted(monkeypatch, tmp_path):
    """Fails if the source line does not count both file values the environment overrides."""
    path = _folder(
        monkeypatch,
        tmp_path,
        "PORTDECK_PORT=9124\nPORTDECK_CONTEXT_DENY=prod-*\nPORTDECK_FORWARD_STEADY_SECONDS=30\n",
    )
    monkeypatch.setenv("PORTDECK_PORT", "9300")
    seen: list[str] = []
    resolved = resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read (2 overridden by environment)"]
    assert resolved.port == 9300
    assert resolved.context_deny == ("demo-*",)
    assert resolved.forward_steady == 30


def test_no_overlap_keeps_the_line_unchanged(monkeypatch, tmp_path):
    """Fails if the source line changes when the environment overrides none of the file's keys."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=9124\n")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY")
    seen: list[str] = []
    resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read"]


def test_an_environment_key_absent_from_the_file_is_not_counted(monkeypatch, tmp_path):
    """Fails if an environment key the file does not hold is counted as an override."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=9124\n")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "off")
    seen: list[str] = []
    resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read"]


def test_one_override_is_singular_and_counts_an_equal_value(monkeypatch, tmp_path):
    """Fails if a key set non-blank in the environment, even to the file's own value, is not
    counted."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_PORT=9124\n")
    monkeypatch.setenv("PORTDECK_PORT", "9124")
    seen: list[str] = []
    resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read (1 overridden by environment)"]


@pytest.mark.parametrize("raw", ["", "  ", "\t"])
def test_a_blank_environment_value_is_not_counted(monkeypatch, tmp_path, raw):
    """Fails if a blank environment value is counted or cancels the file's value."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_CONTEXT_DENY=prod-*\n")
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", raw)
    seen: list[str] = []
    resolved = resolve_settings(os.environ, report=seen.append)
    assert seen == [f"local settings file {path} read"]
    assert resolved.context_deny == ("prod-*",)


def test_settings_command_prints_the_count_first(monkeypatch, tmp_path):
    """Fails if `portdeck settings` does not print the overridden count on its first line."""
    path = _folder(monkeypatch, tmp_path, "PORTDECK_CONTEXT_DENY=prod-*\n")
    code, lines, _ = _run(monkeypatch, ["settings"])
    assert code == 0
    assert lines[0] == f"portdeck: local settings file {path} read (1 overridden by environment)"


def test_setup_doc_names_the_override_count():
    """Fails if SETUP.md stops saying the file's line names the overridden count."""
    text = (Path(__file__).resolve().parents[1] / "docs" / "SETUP.md").read_text(encoding="utf-8")
    assert "(N overridden by environment)" in " ".join(text.split())
