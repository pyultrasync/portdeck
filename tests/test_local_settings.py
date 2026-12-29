"""The per-user settings file layered under the environment."""

import os
import shutil
from pathlib import Path

import pytest
from dotenv import dotenv_values

from portdeck import cli, settings
from portdeck.settings import (
    SettingsError,
    _local_values,
    load_settings,
    resolve_settings,
)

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
)


def _clear_env(monkeypatch) -> None:
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)


def _template() -> str:
    return (ROOT / ".env.example").read_text()


def _fill(text: str, key: str, value: str) -> str:
    shown = [line for line in text.splitlines() if line.startswith(f"# {key}=")]
    assert len(shown) == 1
    return text.replace(f"{shown[0]}\n", f"{key}={value}\n", 1)


def _run(argv) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _deny_file(tmp_path) -> None:
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    text = _fill(_template(), "PORTDECK_REGISTRY", str(services))
    settings.USER_FILE.write_text(_fill(text, "PORTDECK_CONTEXT_DENY", "demo-*"))


def test_the_parser_reads_the_real_template_like_dotenv():
    """Fails if the in-repo parser reads the real template differently from python-dotenv."""
    path = ROOT / ".env.example"
    expected = {key: value or "" for key, value in dotenv_values(path).items()}
    parsed = _local_values(path)
    assert parsed == expected
    assert all(value == "" for value in parsed.values())


def test_an_unfilled_copied_template_resolves_to_every_default(monkeypatch):
    """Fails if a copied but unfilled template changes any setting from its default."""
    _clear_env(monkeypatch)
    shutil.copy(ROOT / ".env.example", settings.USER_FILE)
    resolved = resolve_settings(os.environ)
    assert resolved == load_settings({})
    assert resolved.context_deny == ()
    assert resolved.discovery_contexts == ()
    assert resolved.forward_steady == 60
    assert resolved.page_forward is True
    assert resolved.page_add_service is True
    assert resolved.up_defer_forward is True
    assert resolved.page_discovery is True


def test_a_comment_after_a_key_is_never_its_value(monkeypatch):
    """Fails if a comment after `KEY=` or after a value is read as part of the value."""
    _clear_env(monkeypatch)
    local = settings.USER_FILE
    local.write_text("PORTDECK_CONTEXT_DENY=  # prod-*\nPORTDECK_PAGE_FORWARD=\t# on\n")
    resolved = resolve_settings(os.environ)
    assert resolved.context_deny == ()
    assert resolved.page_forward is True

    local.write_text("PORTDECK_CONTEXT_DENY=prod-* # never prod\n")
    assert resolve_settings(os.environ).context_deny == ("prod-*",)


def test_no_local_file_gives_the_defaults_without_error(monkeypatch):
    """Fails if a missing settings file raises or changes any default."""
    _clear_env(monkeypatch)
    assert resolve_settings(os.environ) == load_settings({})


def test_a_deny_pattern_only_in_the_file_refuses_forward_before_kubectl(
    monkeypatch, tmp_path, kubectl, capsys
):
    """Fails if a deny pattern only in the settings file does not refuse before kubectl."""
    _clear_env(monkeypatch)
    _deny_file(tmp_path)
    assert _run(["forward"]) == 1
    rows = capsys.readouterr().out.splitlines()
    assert rows and all("\tdenied\t0\t" in row for row in rows)
    assert kubectl.calls == []


def test_a_non_blank_environment_value_wins(monkeypatch):
    """Fails if a non-blank environment value does not win over the file's value."""
    _clear_env(monkeypatch)
    settings.USER_FILE.write_text("PORTDECK_CONTEXT_DENY=demo-*\nPORTDECK_PORT=9001\n")
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "other-*")
    monkeypatch.setenv("PORTDECK_PORT", "9002")
    resolved = resolve_settings(os.environ)
    assert resolved.context_deny == ("other-*",)
    assert resolved.port == 9002


@pytest.mark.parametrize("raw", ["", "  ", "\t"])
def test_a_blank_environment_value_never_cancels_the_file(monkeypatch, tmp_path, kubectl, raw):
    """Fails if a blank environment value cancels the file's deny pattern and fails open."""
    _clear_env(monkeypatch)
    _deny_file(tmp_path)
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", raw)
    assert resolve_settings(os.environ).context_deny == ("demo-*",)
    assert _run(["forward"]) == 1
    assert kubectl.calls == []


@pytest.mark.parametrize("command", ["settings", "services", "serve", "forward", "up"])
def test_every_command_resolves_through_the_local_file(monkeypatch, kubectl, capsys, command):
    """Fails if any command reads its settings without the per-user settings file."""
    _clear_env(monkeypatch)
    settings.USER_FILE.write_text("PORTDECK_PORT=nope\n")
    assert _run([command]) == 2
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert lines[0].startswith("portdeck: local settings file ") and lines[0].endswith(" read")
    assert lines[1].startswith("portdeck: PORTDECK_PORT ") and err.count("\n") == 2
    assert kubectl.calls == []


def test_the_cli_reads_no_setting_through_load_settings():
    """Fails if the cli imports or calls load_settings instead of resolve_settings."""
    assert not hasattr(cli, "load_settings")
    assert "load_settings(" not in Path(cli.__file__).read_text()


def test_a_filled_folder_env_changes_no_setting(monkeypatch, tmp_path, capsys):
    """Fails if a filled .env in the working directory changes any setting."""
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "PORTDECK_PORT=9999\n"
        "PORTDECK_CONTEXT_DENY=demo-*\n"
        "PORTDECK_PAGE_FORWARD=1\n"
        "PORTDECK_PAGE_ADD_SERVICE=1\n"
        "PORTDECK_PAGE_DISCOVERY=1\n"
        "PORTDECK_UP_DEFER_FORWARD=1\n"
    )
    assert not settings.USER_FILE.exists()
    assert resolve_settings(os.environ) == load_settings({})
    assert _run(["settings"]) == 0
    out = capsys.readouterr().out
    assert "port: 8790" in out
    assert "context deny: (none)" in out


def test_a_line_that_is_not_key_value_is_one_readable_line():
    """Fails if a line without `=` is accepted or reported over more than one line."""
    settings.USER_FILE.write_text("PORTDECK_PORT\n")
    with pytest.raises(SettingsError, match="line 1 is not KEY=VALUE") as caught:
        resolve_settings(os.environ)
    assert "\n" not in str(caught.value)


def test_setup_states_the_precedence():
    """Fails if SETUP.md stops stating that a blank environment value never cancels the file."""
    text = (ROOT / "docs" / "SETUP.md").read_text()
    sentence = (
        "a non-blank\nenvironment value wins over the file's, and a blank one never cancels it"
    )
    assert sentence in text


PER_USER = "~/.config/portdeck/settings.env"


def test_the_template_and_setup_name_the_per_user_file():
    """Fails if the template or SETUP.md stops naming the per-user file as the only one read."""
    template = (ROOT / ".env.example").read_text()
    setup = " ".join((ROOT / "docs" / "SETUP.md").read_text().split())
    assert f"Copy to {PER_USER}" in template.splitlines()[0]
    assert "Copy to .env" not in template
    assert f"Copy `.env.example` to `{PER_USER}`" in setup
    assert f"Set it in `{PER_USER}` or in the environment." in setup
    assert "`.env.example` to `.env`" not in setup
    assert f"The file is `{PER_USER}`" in setup
    assert "A `.env` in the directory a command runs from is never read" in setup
    joined = template.replace("\n# ", " ")
    assert "A .env in the folder a command runs from is never read." in joined
