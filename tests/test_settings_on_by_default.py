"""The page switches, leftover ending and the steady reset are on when blank (invented names)."""

import os
from pathlib import Path

import pytest

from portdeck import cli
from portdeck.proxy import PROBE_ROUTE
from portdeck.settings import (
    DEFAULT_STEADY,
    STEADY_OFF,
    SWITCH_OFF,
    SWITCH_ON,
    Settings,
    SettingsError,
    load_settings,
)

ROOT = Path(__file__).resolve().parent.parent
FLAGS = {
    "PORTDECK_PAGE_FORWARD": "page_forward",
    "PORTDECK_PAGE_ADD_SERVICE": "page_add_service",
    "PORTDECK_PAGE_DISCOVERY": "page_discovery",
    "PORTDECK_UP_END_LEFTOVERS": "up_end_leftovers",
}
STEADY = "PORTDECK_FORWARD_STEADY_SECONDS"
DEFER = "PORTDECK_UP_DEFER_FORWARD"


@pytest.mark.parametrize("raw", [None, "", " ", "\t"])
@pytest.mark.parametrize("key", sorted(FLAGS))
def test_an_absent_or_blank_switch_is_on(key, raw):
    """Fails if an absent or blank switch is off."""
    env = {} if raw is None else {key: raw}
    assert getattr(load_settings(env), FLAGS[key]) is True


@pytest.mark.parametrize("word", SWITCH_OFF + tuple(w.upper() for w in SWITCH_OFF))
@pytest.mark.parametrize("key", sorted(FLAGS))
def test_each_off_word_turns_a_switch_off(key, word):
    """Fails if a SWITCH_OFF word, in either case, leaves a switch on."""
    assert getattr(load_settings({key: word}), FLAGS[key]) is False


def test_a_blank_steady_setting_is_sixty_seconds():
    """Fails if an absent or blank steady setting is not DEFAULT_STEADY."""
    assert DEFAULT_STEADY == 60
    for env in ({}, {STEADY: ""}, {STEADY: "  "}):
        assert load_settings(env).forward_steady == DEFAULT_STEADY


def test_each_steady_off_word_turns_the_reset_off():
    """Fails if a STEADY_OFF word, in either case, leaves the reset on, or "0" is an off word."""
    assert STEADY_OFF == ("false", "off", "no")
    for word in STEADY_OFF + tuple(w.upper() for w in STEADY_OFF):
        assert load_settings({STEADY: word}).forward_steady is None


def test_an_explicit_steady_number_keeps_its_meaning():
    """Fails if a padded number is not read or 0 is not refused in one line."""
    assert load_settings({STEADY: " 90 "}).forward_steady == 90
    with pytest.raises(SettingsError, match=f"^{STEADY} ") as caught:
        load_settings({STEADY: "0"})
    assert "\n" not in str(caught.value)


def test_deferred_start_is_on_when_blank():
    """Fails if a blank deferred-start setting is off or a SWITCH_ON word leaves it off."""
    for env in ({}, {DEFER: ""}, {DEFER: " "}):
        assert load_settings(env).up_defer_forward is True
    for word in SWITCH_ON:
        assert load_settings({DEFER: word}).up_defer_forward is True


def test_the_dataclass_defaults_equal_the_blank_defaults():
    """Fails if a Settings field default differs from what an empty environment resolves to."""
    built = Settings(port=9123, registry_path=Path("/nonexistent"))
    loaded = load_settings({})
    for name in (*FLAGS.values(), "forward_steady", "up_defer_forward"):
        assert getattr(built, name) == getattr(loaded, name)


def test_up_with_no_setting_serves_the_page_routes(tmp_path, monkeypatch):
    """Fails if `up` with no PORTDECK_* setting does not serve the forward, add and probe routes."""
    for key in list(os.environ):
        if key.startswith("PORTDECK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    paths = [route.path for route in recorded[0].routes]
    for path in (
        "/forward/{service}/start",
        "/forward/{service}/stop",
        "/services/preview",
        "/services/add",
        PROBE_ROUTE,
    ):
        assert path in paths


def _setup_entry(key: str) -> str:
    setup = (ROOT / "docs" / "SETUP.md").read_text()
    entry = setup.split(f"- `{key}`:", 1)[1].split("\n- ", 1)[0]
    return " ".join(entry.split())


def test_setup_states_each_blank_default():
    """Fails if docs/SETUP.md does not state the new blank defaults, or deferred start's."""
    for key in FLAGS:
        assert "Default blank: on" in _setup_entry(key)
    assert "Default blank: 60 seconds" in _setup_entry(STEADY)
    assert "Default blank: on" in _setup_entry(DEFER)


def _template_comment(key: str) -> str:
    lines = (ROOT / ".env.example").read_text().splitlines()
    j = next(i for i, line in enumerate(lines) if line.startswith(f"# {key}=")) - 1
    comment = []
    while j >= 0 and lines[j].startswith("# "):
        comment.insert(0, lines[j][2:])
        j -= 1
    return " ".join(comment)


def test_the_template_states_each_blank_default():
    """Fails if .env.example does not state the new blank defaults, or deferred start's."""
    for key in FLAGS:
        assert "Blank means on" in _template_comment(key)
    assert "Blank means 60" in _template_comment(STEADY)
    assert "Blank means on when PORTDECK_PAGE_FORWARD is on" in _template_comment(DEFER)
    assert "Services named on the `up` command line still start at launch" in _template_comment(
        DEFER
    )
    assert "starts every forward at launch instead of refusing" in _template_comment(DEFER)
    assert "Blank means off" not in _template_comment(DEFER)
