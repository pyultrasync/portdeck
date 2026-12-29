from pathlib import Path

import pytest

from portdeck.settings import DEFAULT_PORT, SettingsError, denied_pattern, load_settings


def test_an_empty_environment_gives_the_defaults():
    """Fails if a blank environment stops resolving to port 8790 and the home config file."""
    settings = load_settings({})
    assert settings.port == DEFAULT_PORT == 8790
    assert settings.registry_path == Path("~/.config/portdeck/services.toml").expanduser()


def test_blank_values_mean_the_defaults():
    """Fails if a copied template with blank values is read as anything but the defaults."""
    assert load_settings({"PORTDECK_PORT": "", "PORTDECK_REGISTRY": " "}) == load_settings({})


def test_set_values_are_used():
    """Fails if a valid port or registry path in the environment is ignored."""
    settings = load_settings({"PORTDECK_PORT": "9001", "PORTDECK_REGISTRY": "/tmp/s.toml"})
    assert settings.port == 9001
    assert settings.registry_path == Path("/tmp/s.toml")


@pytest.mark.parametrize("raw", ["abc", "80", "70000", "8790.5"])
def test_an_unusable_port_raises_one_readable_line(raw):
    """Fails if a bad port is accepted, or the error is not a single PORTDECK_PORT line."""
    with pytest.raises(SettingsError, match="^PORTDECK_PORT ") as caught:
        load_settings({"PORTDECK_PORT": raw})
    assert "\n" not in str(caught.value)


def test_context_deny_is_empty_when_absent_or_blank():
    """Fails if an absent or whitespace-only PORTDECK_CONTEXT_DENY stops meaning no denied contexts."""
    assert load_settings({}).context_deny == ()
    assert load_settings({"PORTDECK_CONTEXT_DENY": "  "}).context_deny == ()


def test_context_deny_loads_trimmed_patterns_in_order():
    """Fails if patterns are not split on commas, trimmed, and kept in the order given."""
    settings = load_settings({"PORTDECK_CONTEXT_DENY": " prod-* , *-live,staging-[ab]"})
    assert settings.context_deny == ("prod-*", "*-live", "staging-[ab]")


@pytest.mark.parametrize("raw", ["prod-*,,dev", "prod-*,", ",", " , ", "prod-[ab"])
def test_an_unusable_context_deny_raises_one_readable_line(raw):
    """Fails if an empty or unclosed-bracket pattern is accepted, or the error is not one line."""
    with pytest.raises(SettingsError, match="^PORTDECK_CONTEXT_DENY ") as caught:
        load_settings({"PORTDECK_CONTEXT_DENY": raw})
    assert "\n" not in str(caught.value)


def test_denied_pattern_returns_the_first_match_or_none():
    """Fails if the deny matcher stops returning the first matching pattern, case-sensitively."""
    assert denied_pattern("prod-east", ("*-live", "prod-*")) == "prod-*"
    assert denied_pattern("Prod-east", ("prod-*",)) is None
    assert denied_pattern("demo", ()) is None
