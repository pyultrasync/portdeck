"""`export` words and quoted values in the settings file."""

import os
from pathlib import Path

import pytest

from portdeck import settings
from portdeck.settings import SettingsError, _local_values, resolve_settings

ROOT = Path(__file__).resolve().parents[1]


def _parse(tmp_path, text):
    path = tmp_path / "s.env"
    path.write_text(text, encoding="utf-8")
    return _local_values(path)


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ('KEY="value"', "value"),
        ("KEY='value'", "value"),
        ("export KEY=value", "value"),
        ('export KEY="value"', "value"),
        ("export KEY='value'", "value"),
        ('KEY=""', ""),
        ("KEY=''", ""),
        ('KEY=" a b "', " a b "),
        ('KEY="value" # note', "value"),
        ("export\tKEY=value", "value"),
        ('  export   KEY = "value"  ', "value"),
    ],
)
def test_export_and_one_quote_pair_are_dropped(tmp_path, line, value):
    """Fails if a leading `export` or a surrounding quote pair stays in the parsed line."""
    assert _parse(tmp_path, line + "\n") == {"KEY": value}


@pytest.mark.parametrize("line", ["export=1", "export = 1"])
def test_a_key_named_export_is_still_a_key(tmp_path, line):
    """Fails if a key named export is taken for the leading word."""
    assert _parse(tmp_path, line + "\n") == {"export": "1"}


@pytest.mark.parametrize(
    ("line", "value"),
    [('KEY=value"', 'value"'), ('KEY=va"lu"e', 'va"lu"e')],
)
def test_quotes_that_do_not_open_the_value_are_literal(tmp_path, line, value):
    """Fails if a quote is dropped from a value that does not start with one."""
    assert _parse(tmp_path, line + "\n") == {"KEY": value}


@pytest.mark.parametrize(
    "line",
    [
        "KEY=\"value'",
        "KEY='value\"",
        'KEY="value',
        "KEY='value",
        'KEY="',
        "KEY='",
        "export",
        "export KEY",
        "KEY",
        "export A B=1",
    ],
)
def test_an_unusable_line_is_one_readable_line(tmp_path, line):
    """Fails if an unmatched quote or a bad key is accepted or reported over several lines."""
    with pytest.raises(SettingsError, match="line 2 is not KEY=VALUE") as caught:
        _parse(tmp_path, "OK=1\n" + line + "\n")
    assert "\n" not in str(caught.value)


def test_resolved_settings_read_export_and_quotes(monkeypatch):
    """Fails if the resolved settings keep the `export` word or the quotes."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    text = "export PORTDECK_PORT=\"9001\"\nPORTDECK_CONTEXT_DENY='prod-*'\n"
    settings.USER_FILE.write_text(text, encoding="utf-8")
    resolved = resolve_settings(os.environ)
    assert resolved.port == 9001
    assert resolved.context_deny == ("prod-*",)


def test_setup_states_export_and_quotes():
    """Fails if SETUP.md stops saying that `export` and one quote pair are accepted."""
    text = (ROOT / "docs" / "SETUP.md").read_text(encoding="utf-8")
    assert (
        "A line may start with `export ` and a value may sit inside one pair of "
        "matching `\"` or `'` quotes"
    ) in " ".join(text.split())
