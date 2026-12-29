"""The `set` command: one key of the per-user settings file, previewed by default, written only with
--confirm, refused in one line with exit 2. Invented names only; every file lives under tmp_path."""

import errno
import os
import stat
from dataclasses import fields

import pytest

from portdeck import cli, settings, settings_rewrite
from portdeck.settings import Settings, SettingsError, resolve_settings

DENY_LINE = "export PORTDECK_CONTEXT_DENY='prod-*'  # keep out"
SAMPLE = f"""\
# invented settings for the command tests

{DENY_LINE}
# PORTDECK_PORT=8790
PORTDECK_PORT=9001
# an unrelated key
DEMO_COLOUR=green
"""
SET_PORT = "PORTDECK_PORT=9100"
PORT_SHOWN = "- PORTDECK_PORT=9001\n+ PORTDECK_PORT=9100\n"
CONFIRM = pytest.mark.parametrize("flags", [[], ["--confirm"]], ids=["preview", "confirm"])


@pytest.fixture
def user_file(monkeypatch, tmp_path):
    """The per-user settings file's path, not yet written, in an existing folder."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    folder = tmp_path / "cfg"
    folder.mkdir()
    path = folder / "settings.env"
    monkeypatch.setattr(settings, "USER_FILE", path)
    return path


def _run(capsys, *argv) -> tuple[int, str, list[str]]:
    with pytest.raises(SystemExit) as caught:
        cli.main(["set", *argv])
    out, err = capsys.readouterr()
    return caught.value.code, out, err.splitlines()


def _held(folder) -> dict:
    """Every path below `folder` with its bytes, or None for a folder."""
    return {path: path.read_bytes() if path.is_file() else None for path in folder.rglob("*")}


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _fail(*args, **kwargs):
    raise OSError(errno.EIO, "invented failure")


def test_without_confirm_previews_only(user_file, capsys):
    """Fails if set without --confirm writes anything or prints other than the changed line."""
    user_file.write_text(SAMPLE)
    before = _held(user_file.parent)
    code, out, err = _run(capsys, SET_PORT)
    assert code == 0
    assert out == PORT_SHOWN
    assert any(str(user_file) in line for line in err)
    assert any("--confirm" in line for line in err)
    assert _held(user_file.parent) == before


def test_confirm_writes_and_keeps_each_earlier_file(user_file, capsys):
    """Fails if a confirmed value does not read back, an owner-only copy of the exact earlier
    bytes is not kept each time, or the file's own mode changes."""
    user_file.write_text(SAMPLE)
    user_file.chmod(0o640)
    for number, port in enumerate((9100, 9200), start=1):
        earlier = user_file.read_bytes()
        code, _, err = _run(capsys, f"PORTDECK_PORT={port}", "--confirm")
        assert code == 0
        assert resolve_settings({}).port == port
        copy = user_file.with_name(f"settings.env.{number}.bak")
        assert copy.read_bytes() == earlier
        assert _mode(copy) == 0o600
        assert str(copy) in err[-1]
        assert _mode(user_file) == 0o640
    assert len(_held(user_file.parent)) == 3


def test_a_missing_file_is_created_owner_only(user_file, monkeypatch, capsys):
    """Fails if a preview creates anything, or a confirmed change of a missing file does not
    create it owner-only, in owner-only folders, holding only the key."""
    cfg = user_file.parent
    path = cfg / "outer" / "inner" / "settings.env"
    monkeypatch.setattr(settings, "USER_FILE", path)
    code, out, _ = _run(capsys, SET_PORT)
    assert code == 0
    assert out == "- (PORTDECK_PORT not set)\n+ PORTDECK_PORT=9100\n"
    assert _held(cfg) == {}
    code, _, _ = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert _held(cfg) == {
        cfg / "outer": None,
        cfg / "outer" / "inner": None,
        path: b"PORTDECK_PORT=9100\n",
    }
    assert _mode(path) == 0o600
    assert _mode(path.parent) == _mode(path.parent.parent) == 0o700


@CONFIRM
@pytest.mark.parametrize("present", [False, True], ids=["missing", "present"])
@pytest.mark.parametrize(
    "pair",
    [
        pytest.param("PORTDECK_DEMO=1", id="unknown-key"),
        pytest.param("portdeck_port=9100", id="lower-case-key"),
        pytest.param("# PORTDECK_PORT=9100", id="commented-key"),
        pytest.param("DEMO_COLOUR=blue", id="unrelated-key"),
        pytest.param("PORTDECK_PORT", id="no-equals"),
        pytest.param("PORTDECK_PORT=demo", id="port-word"),
        pytest.param("PORTDECK_PORT=80", id="port-80"),
        pytest.param("PORTDECK_CONTEXT_DENY=demo-*,,sample-*", id="empty-pattern"),
        pytest.param("PORTDECK_CONTEXT_DENY=demo-[ab", id="unclosed-bracket"),
        pytest.param("PORTDECK_PAGE_FORWARD=maybe", id="switch-word"),
        pytest.param("PORTDECK_CONTEXT_DENY=", id="blank"),
        pytest.param("PORTDECK_CONTEXT_DENY=   ", id="spaces"),
        pytest.param("PORTDECK_CONTEXT_DENY=demo-*\nDEMO_COLOUR=blue", id="newline"),
        pytest.param("PORTDECK_CONTEXT_DENY=demo-* # note", id="comment-mark"),
        pytest.param("PORTDECK_CONTEXT_DENY=demo-\udcff", id="surrogate"),
    ],
)
def test_a_refused_change_is_one_line_and_writes_nothing(user_file, capsys, pair, present, flags):
    """Fails if a refused change does not exit 2 with one line alone, or writes anything."""
    if present:
        user_file.write_text(SAMPLE)
    before = _held(user_file.parent)
    code, out, err = _run(capsys, pair, *flags)
    assert code == 2
    assert out == ""
    assert len(err) == 1
    assert err[0].startswith("portdeck: ")
    assert _held(user_file.parent) == before


@CONFIRM
def test_an_environment_override_is_named_once(user_file, monkeypatch, capsys, flags):
    """Fails if an environment variable that wins is not named exactly once, or stops the write."""
    user_file.write_text(SAMPLE)
    monkeypatch.setenv("PORTDECK_PORT", "9300")
    code, out, err = _run(capsys, SET_PORT, *flags)
    assert code == 0
    assert out == PORT_SHOWN
    assert err.count("portdeck: " + cli.SET_OVERRIDDEN.format(key="PORTDECK_PORT")) == 1
    assert resolve_settings({}).port == (9100 if flags else 9001)


@CONFIRM
def test_a_blank_environment_variable_is_not_named(user_file, monkeypatch, capsys, flags):
    """Fails if a blank environment variable, which never wins, is reported as winning."""
    user_file.write_text(SAMPLE)
    monkeypatch.setenv("PORTDECK_PORT", "  ")
    code, _, err = _run(capsys, SET_PORT, *flags)
    assert code == 0
    assert "portdeck: " + cli.SET_OVERRIDDEN.format(key="PORTDECK_PORT") not in err


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_only_the_changed_line_differs(user_file, capsys, ending):
    """Fails if any byte outside the deny list's line changes, its `export ` goes, or the new
    list does not read back."""
    old = SAMPLE.replace("\n", ending).encode()
    user_file.write_bytes(old)
    new_line = "export PORTDECK_CONTEXT_DENY=prod-*,*-live"
    code, out, _ = _run(capsys, "PORTDECK_CONTEXT_DENY=prod-*,*-live", "--confirm")
    assert code == 0
    assert out == f"- {DENY_LINE}\n+ {new_line}\n"
    assert user_file.read_bytes() == old.replace(DENY_LINE.encode(), new_line.encode())
    assert resolve_settings({}).context_deny == ("prod-*", "*-live")


def test_an_unset_key_is_appended_on_its_own_line(user_file, capsys):
    """Fails if a commented-out key is taken as set, or the new line joins an unended last line."""
    old = "# PORTDECK_PORT=8790\nDEMO_COLOUR=green"
    user_file.write_text(old)
    code, _, _ = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert user_file.read_bytes() == f"{old}\nPORTDECK_PORT=9100\n".encode()
    assert resolve_settings({}).port == 9100


def test_the_last_of_a_repeated_key_is_changed(user_file, capsys):
    """Fails if the line changed is not the last one setting the key, the one the loader keeps."""
    user_file.write_text("PORTDECK_PORT=9001\nPORTDECK_PORT=9002\nDEMO_COLOUR=green\n")
    code, out, _ = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert out == "- PORTDECK_PORT=9002\n+ PORTDECK_PORT=9100\n"
    assert user_file.read_text() == "PORTDECK_PORT=9001\nPORTDECK_PORT=9100\nDEMO_COLOUR=green\n"
    assert resolve_settings({}).port == 9100


def test_a_value_starting_with_a_comment_mark_is_quoted(user_file, capsys):
    """Fails if a value the loader would read as a comment is written bare."""
    user_file.write_text(SAMPLE)
    code, _, _ = _run(capsys, "PORTDECK_CONTEXT_DENY=#demo", "--confirm")
    assert code == 0
    assert 'export PORTDECK_CONTEXT_DENY="#demo"\n' in user_file.read_text()
    assert resolve_settings({}).context_deny == ("#demo",)


def test_the_same_value_writes_nothing(user_file, capsys):
    """Fails if confirming the value already held saves a copy or rewrites the file."""
    user_file.write_text(SAMPLE)
    before = _held(user_file.parent)
    inode = user_file.stat().st_ino
    code, _, err = _run(capsys, "PORTDECK_PORT=9001", "--confirm")
    assert code == 0
    assert "nothing written" in err[-1]
    assert _held(user_file.parent) == before
    assert user_file.stat().st_ino == inode


@CONFIRM
@pytest.mark.parametrize(
    "extra",
    [b"not a pair\n", b"DEMO_NAME=\xff\xfe\n", b"PORTDECK_PAGE_FORWARD=maybe\n"],
    ids=["not-a-pair", "not-utf-8", "other-invalid-value"],
)
def test_a_file_the_loader_refuses_is_not_changed(user_file, capsys, extra, flags):
    """Fails if a file that would not load after the change is written, or not refused in one
    line."""
    user_file.write_bytes(SAMPLE.encode() + extra)
    before = _held(user_file.parent)
    code, out, err = _run(capsys, SET_PORT, *flags)
    assert code == 2
    assert out == ""
    assert len(err) == 1
    assert err[0].startswith("portdeck: ")
    assert _held(user_file.parent) == before


def test_an_invalid_held_value_can_be_corrected(user_file, capsys):
    """Fails if the changed key's own invalid value blocks the change that corrects it."""
    user_file.write_text("PORTDECK_PORT=80\n")
    code, out, _ = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert out == "- PORTDECK_PORT=80\n+ PORTDECK_PORT=9100\n"
    assert resolve_settings({}).port == 9100


@pytest.mark.parametrize(
    "text", ["PORTDECK_CONTEXT_DENY=demo-*\n", "not a pair\n"], ids=["valid", "broken"]
)
def test_a_folder_env_is_neither_read_nor_named(user_file, tmp_path, monkeypatch, capsys, text):
    """Fails if creating the user file reads, refuses or names a .env in the working directory."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(text)
    code, _, err = _run(capsys, SET_PORT)
    assert code == 0
    assert err == [
        f"portdeck: settings file {user_file}",
        "portdeck: nothing written; run again with --confirm to write it",
    ]
    code, _, err = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert err == [
        f"portdeck: settings file {user_file}",
        f"portdeck: settings file {user_file} created",
    ]
    assert user_file.read_text() == SET_PORT + "\n"


def test_a_symbolic_link_is_written_through(user_file, tmp_path, capsys):
    """Fails if a settings file that is a symbolic link is replaced by a plain file."""
    target = tmp_path / "kept" / "real.env"
    target.parent.mkdir()
    target.write_text(SAMPLE)
    user_file.symlink_to(target)
    code, _, _ = _run(capsys, SET_PORT, "--confirm")
    assert code == 0
    assert user_file.is_symlink()
    assert user_file.readlink() == target
    assert not target.is_symlink()
    assert target.read_text() == SAMPLE.replace("PORTDECK_PORT=9001", SET_PORT)


@pytest.mark.parametrize(
    ("call", "present"),
    [("fsync", False), ("fsync", True), ("replace", True)],
    ids=["fsync-missing", "fsync-present", "replace-present"],
)
def test_a_failed_write_leaves_the_folder_unchanged(user_file, monkeypatch, capsys, call, present):
    """Fails if a write that fails part way does not exit 2, or leaves a new, partial or changed
    file."""
    if present:
        user_file.write_text(SAMPLE)
    before = _held(user_file.parent)
    monkeypatch.setattr(os, call, _fail)
    code, _, err = _run(capsys, SET_PORT, "--confirm")
    assert code == 2
    assert err[-1].startswith("portdeck: ")
    assert "invented failure; nothing was written" in err[-1]
    assert _held(user_file.parent) == before


@pytest.mark.parametrize("present", [False, True], ids=["created", "changed"])
def test_a_file_changed_since_the_preview_is_not_written(user_file, present):
    """Fails if a write goes ahead over a file that is not the one previewed."""
    if present:
        user_file.write_text(SAMPLE)
    change = settings_rewrite.plan(SET_PORT)
    user_file.write_text(SAMPLE + "DEMO_SIZE=small\n")
    before = _held(user_file.parent)
    with pytest.raises(SettingsError, match="changed since the preview"):
        settings_rewrite.write(change)
    assert _held(user_file.parent) == before


def test_known_keys_are_the_loaders_own():
    """Fails if a setting is missing from the known keys, or one is listed twice."""
    keys = settings_rewrite.known_keys()
    assert len(set(keys)) == len(keys) == len(fields(Settings))
    assert "PORTDECK_CONTEXT_DENY" in keys
