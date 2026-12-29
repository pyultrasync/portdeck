"""The `edit` and `remove` commands: preview by default, write only with --confirm, refuse in one
line with exit 2. Invented names only; every file lives under tmp_path."""

import os
import stat

import pytest

from portdeck import cli
from portdeck.services_rewrite import Change, Cut, preview

SERVICES_TOML = """\
# invented services for the command tests

[[services]]
name = "demo-orders"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true

[[services]]
name = "sample-billing"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/sample-billing"
remotePort = 8000
localPort = 18081
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
"""


def _services(tmp_path, monkeypatch, write=True):
    folder = tmp_path / "cfg"
    folder.mkdir()
    path = folder / "services.toml"
    if write:
        path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    return path


def _run(argv, capsys) -> tuple[int, str, list[str]]:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    out, err = capsys.readouterr()
    return caught.value.code, out, err.splitlines()


EDIT = ["edit", "sample-billing", "localPort=19000"]
CHANGE = Change("sample-billing", {"localPort": 19000})
REMOVE = ["remove", "sample-billing"]
CUT = Cut("sample-billing")


def _previews_only(tmp_path, monkeypatch, capsys, argv, request) -> None:
    path = _services(tmp_path, monkeypatch)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    code, out, err = _run(argv, capsys)
    assert code == 0
    assert out == preview(old, path, request).text
    assert path.read_bytes() == old
    assert sorted(os.listdir(path.parent)) == listing
    assert "--confirm" in err[-1]


def _applies(tmp_path, monkeypatch, capsys, argv, request) -> None:
    path = _services(tmp_path, monkeypatch)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    shown = preview(old, path, request)
    code, out, err = _run([*argv, "--confirm"], capsys)
    assert code == 0
    assert out == shown.text
    assert path.read_bytes() == shown.data
    added = sorted(set(os.listdir(path.parent)) - set(listing))
    assert len(added) == 1 and added[0].endswith(".bak")
    copy = path.parent / added[0]
    assert copy.read_bytes() == old
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    assert str(copy) in err[-1]


def test_edit_without_confirm_previews_only(tmp_path, monkeypatch, capsys):
    """Fails if edit without --confirm writes anything or prints other than the preview."""
    _previews_only(tmp_path, monkeypatch, capsys, EDIT, CHANGE)


def test_remove_without_confirm_previews_only(tmp_path, monkeypatch, capsys):
    """Fails if remove without --confirm writes anything or prints other than the outgoing
    text."""
    _previews_only(tmp_path, monkeypatch, capsys, REMOVE, CUT)


def test_edit_with_confirm_applies_and_keeps_a_copy(tmp_path, monkeypatch, capsys):
    """Fails if edit --confirm does not write the preview and keep one owner-only copy."""
    _applies(tmp_path, monkeypatch, capsys, EDIT, CHANGE)


def test_remove_with_confirm_applies_and_keeps_a_copy(tmp_path, monkeypatch, capsys):
    """Fails if remove --confirm does not write the preview and keep one owner-only copy."""
    _applies(tmp_path, monkeypatch, capsys, REMOVE, CUT)


def test_values_are_typed_by_key(tmp_path, monkeypatch, capsys):
    """Fails if a port is not written as a whole number or readOnly as a flag."""
    path = _services(tmp_path, monkeypatch)
    code, _, _ = _run(
        ["edit", "sample-billing", "localPort=19000", "readOnly=false", "--confirm"], capsys
    )
    assert code == 0
    text = path.read_text()
    assert "localPort = 19000\n" in text
    assert "readOnly = false\n" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["edit", "nobody", "environment=staging"],
        ["edit", "sample-billing", "localPort=abc"],
        ["edit", "sample-billing", "localPort"],
        ["edit", "sample-billing", "environment=a", "environment=a"],
        ["edit", "sample-billing", "name=demo-orders"],
        ["edit", "sample-billing", "name="],
        ["remove", "nobody"],
    ],
    ids=[
        "unknown", "invalid-port", "no-equals", "twice", "rename-taken", "rename-blank",
        "remove-unknown",
    ],
)
def test_a_refused_request_exits_2_and_writes_nothing(tmp_path, monkeypatch, capsys, argv):
    """Fails if a refused request does not exit 2 with one line, or writes anything."""
    path = _services(tmp_path, monkeypatch)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    code, out, err = _run([*argv, "--confirm"], capsys)
    assert code == 2
    assert err[-1].startswith("portdeck: ")
    assert out == ""
    assert path.read_bytes() == old
    assert sorted(os.listdir(path.parent)) == listing


def test_a_missing_services_file_exits_2(tmp_path, monkeypatch, capsys):
    """Fails if a missing services file is not refused, or anything is created."""
    path = _services(tmp_path, monkeypatch, write=False)
    code, out, err = _run(["remove", "sample-billing", "--confirm"], capsys)
    assert code == 2
    assert out == ""
    assert err[-1] == f"portdeck: services file not found: {path}"
    assert os.listdir(path.parent) == []


def test_a_stated_call_wait_survives_an_edit_and_can_be_changed(tmp_path, monkeypatch, capsys):
    """Fails if an entry holding callWaitSeconds cannot be edited, or the wait cannot be changed."""
    path = _services(tmp_path, monkeypatch)
    path.write_text(SERVICES_TOML + "callWaitSeconds = 45\n")
    code, _, _ = _run(["edit", "sample-billing", "environment=staging", "--confirm"], capsys)
    assert code == 0
    assert "callWaitSeconds = 45\n" in path.read_text()
    code, _, _ = _run(["edit", "sample-billing", "callWaitSeconds=120", "--confirm"], capsys)
    assert code == 0
    assert "callWaitSeconds = 120\n" in path.read_text()


RENAME = ["edit", "sample-billing", "name=sample-invoices"]
RENAMED = Change("sample-billing", {"name": "sample-invoices"})


def test_rename_without_confirm_previews_only(tmp_path, monkeypatch, capsys):
    """Fails if a rename without --confirm writes anything or does not show the new name."""
    _previews_only(tmp_path, monkeypatch, capsys, RENAME, RENAMED)
    shown = preview(SERVICES_TOML.encode(), tmp_path / "s.toml", RENAMED)
    assert 'name = "sample-invoices"\n' in shown.text


def test_rename_with_confirm_lists_the_new_name_only(tmp_path, monkeypatch, capsys):
    """Fails if a confirmed rename changes another byte or the old name is still listed."""
    _applies(tmp_path, monkeypatch, capsys, RENAME, RENAMED)
    assert (tmp_path / "cfg" / "services.toml").read_text() == SERVICES_TOML.replace(
        'name = "sample-billing"', 'name = "sample-invoices"'
    )
    code, out, _ = _run(["services"], capsys)
    assert code == 0
    names = [line.split("\t")[0] for line in out.splitlines()]
    assert "sample-invoices" in names and "sample-billing" not in names
