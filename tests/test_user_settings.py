"""Only the per-user settings file (~/.config/portdeck/settings.env) is read; a working-directory
.env is not."""

import os
from pathlib import Path

import pytest

from portdeck import cli, settings

# USER_FILE is bound at collection, before the autouse conftest fixture repoints it.
from portdeck.settings import USER_FILE, SettingsError, resolve_settings

USER_TEXT = "PORTDECK_PORT=9124\nPORTDECK_CONTEXT_DENY=user-*\n"
LOCAL_TEXT = "PORTDECK_PORT=9555\nPORTDECK_CONTEXT_DENY=cwd-*\nPORTDECK_PAGE_FORWARD=0\n"


def _place(monkeypatch, tmp_path, user, local):
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(settings, "USER_FILE", USER_FILE)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    user_path = tmp_path / "home" / ".config" / "portdeck" / "settings.env"
    if user is not None:
        user_path.parent.mkdir(parents=True)
        user_path.write_text(user)
    if local is not None:
        (work / ".env").write_text(local)
    return user_path


def test_only_the_user_file_is_read_beside_a_folder_env(monkeypatch, tmp_path):
    """Fails if a working-folder .env is read, or merged, beside the user file."""
    user_path = _place(monkeypatch, tmp_path, USER_TEXT, LOCAL_TEXT)
    seen = []
    resolved = resolve_settings(os.environ, report=seen.append)
    assert resolved.port == 9124
    assert resolved.context_deny == ("user-*",)
    assert resolved.page_forward is True
    assert user_path.is_absolute()
    assert seen == [f"local settings file {user_path} read"]


def test_environment_overrides_the_user_file(monkeypatch, tmp_path):
    """Fails if a non-blank environment value does not win, or a blank one cancels the file's."""
    _place(monkeypatch, tmp_path, USER_TEXT, LOCAL_TEXT)
    monkeypatch.setenv("PORTDECK_PORT", "9300")
    monkeypatch.setenv("PORTDECK_CONTEXT_DENY", "demo-*")
    resolved = resolve_settings(os.environ)
    assert resolved.port == 9300
    assert resolved.context_deny == ("demo-*",)
    monkeypatch.setenv("PORTDECK_PORT", "  ")
    assert resolve_settings(os.environ).port == 9124


@pytest.mark.parametrize("local", [None, LOCAL_TEXT, "not a pair\n"])
def test_a_missing_file_is_reported_only_when_asked(monkeypatch, tmp_path, local):
    """Fails if a missing file is reported unasked, or a working-folder .env changes the
    defaults."""
    _place(monkeypatch, tmp_path, None, local)
    seen = []
    assert resolve_settings(os.environ, report=seen.append) == settings.load_settings({})
    assert seen == []
    resolve_settings(os.environ, report=seen.append, report_missing=True)
    assert seen == [settings.NO_FILE_LINE]


def test_a_broken_user_file_is_one_line_naming_it(monkeypatch, tmp_path):
    """Fails if a broken user file is not refused in one line naming its path."""
    user_path = _place(monkeypatch, tmp_path, "PORTDECK_PORT\n", None)
    with pytest.raises(SettingsError) as caught:
        resolve_settings(os.environ)
    message = str(caught.value)
    assert str(user_path) in message
    assert "line 1 is not KEY=VALUE" in message
    assert "\n" not in message


def test_settings_command_names_the_user_file_first(monkeypatch, tmp_path, capsys):
    """Fails if the settings command does not name the user file first and show its values."""
    user_path = _place(monkeypatch, tmp_path, USER_TEXT, LOCAL_TEXT)
    with pytest.raises(SystemExit) as caught:
        cli.main(["settings"])
    assert caught.value.code == 0
    captured = capsys.readouterr()
    assert captured.err.splitlines()[0] == f"portdeck: local settings file {user_path} read"
    assert "port: 9124\n" in captured.out


def test_user_file_location_is_fixed():
    """Fails if the per-user settings file location changes or is expanded at import."""
    assert USER_FILE == Path("~/.config/portdeck/settings.env")


def test_no_test_reads_the_real_user_file(user_settings):
    """Fails if the autouse fixture does not repoint the user file away from the real home."""
    assert settings.USER_FILE == user_settings
    assert user_settings != USER_FILE
    assert not settings.USER_FILE.expanduser().is_relative_to(Path.home())
    assert not settings.USER_FILE.exists()
