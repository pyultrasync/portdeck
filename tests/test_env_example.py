"""The settings template shows every setting commented out at its default, checked only with
portdeck's own settings reader."""

import os
from collections.abc import Mapping
from dataclasses import MISSING, fields
from pathlib import Path

from portdeck import settings
from portdeck.settings import (
    DEFAULT_PORT,
    DEFAULT_REGISTRY,
    Settings,
    _local_lookup,
    load_settings,
)

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".env.example"
PREFIX = "PORTDECK_"
DEPENDENT = "PORTDECK_PAGE_FORWARD"
NO_LITERAL = ["PORTDECK_CONTEXT_DENY", "PORTDECK_DISCOVERY_CONTEXTS", "PORTDECK_UP_DEFER_FORWARD"]


class _Recorder(Mapping):
    """An empty mapping that records each key looked up in it."""

    def __init__(self):
        self.keys: list[str] = []

    def __getitem__(self, key):
        self.keys.append(key)
        raise KeyError(key)

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0


def _settings_read() -> set[str]:
    recorder = _Recorder()
    load_settings(recorder)
    return set(recorder.keys)


def _assignment(line: str) -> tuple[str, str] | None:
    """(NAME, value) for a commented-out `# NAME=value` template line, else None."""
    if not line.startswith("# "):
        return None
    key, sep, value = line[2:].partition("=")
    if sep and key.isidentifier() and key.startswith(PREFIX):
        return key, value
    return None


def _assignments() -> list[tuple[str, str]]:
    return [a for line in TEMPLATE.read_text().splitlines() if (a := _assignment(line))]


def _template_keys() -> list[str]:
    return [key for key, _ in _assignments()]


def _uncommented(text: str) -> str:
    """`text` with every `# NAME=value` line made active; every other line unchanged."""
    return "".join((line[2:] if _assignment(line) else line) + "\n" for line in text.splitlines())


def _code_defaults() -> dict:
    """Each Settings field's default, taken from the code."""
    defaults = {f.name: f.default for f in fields(Settings) if f.default is not MISSING}
    defaults["port"] = DEFAULT_PORT
    defaults["registry_path"] = DEFAULT_REGISTRY.expanduser()
    assert sorted(defaults) == sorted(f.name for f in fields(Settings))
    return defaults


def _resolve_copy(monkeypatch, text: str) -> Settings:
    """The settings resolved with `text` as the settings file and no PORTDECK_ variable set."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    settings.USER_FILE.write_text(text)
    return settings.resolve_settings(os.environ)


def test_the_template_lists_every_setting_the_code_reads():
    """Fails if a setting load_settings reads is missing from the template, listed twice, or the template lists one it does not read."""
    read = _settings_read()
    keys = _template_keys()
    assert len(read) == len(fields(Settings))
    assert len(keys) == len(set(keys))
    assert sorted(keys) == sorted(read)


def test_each_shown_value_is_the_readers_default():
    """Fails if a template line's shown value resolves to anything but the reader's default."""
    for key, value in _assignments():
        assert load_settings({key: value}) == load_settings({}), key
        if key != DEPENDENT:
            assert load_settings({DEPENDENT: "off", key: value}) == load_settings(
                {DEPENDENT: "off"}
            ), key
    assert [key for key, value in _assignments() if value == ""] == NO_LITERAL


def test_the_template_has_no_active_assignment():
    """Fails if portdeck's reader finds any active assignment, blank or not, in the template."""
    assert _local_lookup(TEMPLATE) == (True, {})


def test_the_template_names_no_loader_portdeck_does_not_use():
    """Fails if the template mentions dotenv, which portdeck's reader does not use."""
    assert "dotenv" not in TEMPLATE.read_text().lower()


def test_every_template_entry_states_what_blank_means():
    """Fails if a template entry's comment does not say what a blank value means."""
    lines = (ROOT / ".env.example").read_text().splitlines()
    comments = {}
    for key in _template_keys():
        start = end = next(
            i for i, line in enumerate(lines) if _assignment(line) and _assignment(line)[0] == key
        )
        while start > 0 and lines[start - 1].startswith("# "):
            start -= 1
        comments[key] = " ".join(line[2:] for line in lines[start:end])
    assert [key for key, text in comments.items() if "Blank means" not in text] == []
    assert "Needs the page's start and stop switch, PORTDECK_PAGE_FORWARD, on" in comments["PORTDECK_UP_DEFER_FORWARD"]


def test_an_unfilled_copied_template_resolves_every_setting_to_its_code_default(monkeypatch):
    """Fails if a copied, unfilled template, read through the commands' settings-file route, changes any setting from its code default."""
    defaults = _code_defaults()
    resolved = _resolve_copy(monkeypatch, TEMPLATE.read_text())
    assert {name: getattr(resolved, name) for name in defaults} == defaults
    assert len(defaults) == len(_settings_read())


def test_a_copy_with_every_line_uncommented_resolves_every_setting_to_its_code_default(monkeypatch):
    """Fails if uncommenting every template line, as shown, changes any setting from its code default."""
    text = _uncommented(TEMPLATE.read_text())
    defaults = _code_defaults()
    resolved = _resolve_copy(monkeypatch, text)
    assert sorted(_local_lookup(settings.USER_FILE)[1]) == sorted(_settings_read())
    assert {name: getattr(resolved, name) for name in defaults} == defaults


def test_the_local_settings_and_registry_files_are_ignored_by_git():
    """Fails if .env or services.toml leave .gitignore, which would risk committing them."""
    ignored = (ROOT / ".gitignore").read_text().split()
    assert ".env" in ignored
    assert "services.toml" in ignored
