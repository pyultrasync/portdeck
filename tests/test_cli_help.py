"""`portdeck --help` and each command's --help say what portdeck does, what a command reads and,
for one that keeps running, its ports and how to stop it."""

import argparse

import pytest

from portdeck import cli
from portdeck.settings import DEFAULT_PORT, DEFAULT_REGISTRY, USER_FILE


def _squash(text: str) -> str:
    """The text with every whitespace character removed, so help wrapping cannot split a phrase."""
    return "".join(text.split())


def _choices() -> dict[str, argparse.ArgumentParser]:
    """Each subcommand's parser by name, taken from the live parser."""
    (action,) = [
        a for a in cli._build_parser()._actions if isinstance(a, argparse._SubParsersAction)
    ]
    return action.choices


def _help(name: str) -> str:
    """One command's --help text with every whitespace character removed."""
    return _squash(_choices()[name].format_help())


def test_top_level_help_drops_never_raises_and_describes_portdeck():
    """Fails if the top-level help says 'never raises' or stops naming both service kinds."""
    text = cli._build_parser().format_help()
    assert "never raises" not in " ".join(text.split())
    assert _squash(cli.DESCRIPTION) in _squash(text)
    for phrase in (
        "Kubernetes services",
        "port-forward",
        "URL services",
        "on this machine or a remote host",
        "OpenAPI",
        "requests",
    ):
        assert _squash(phrase) in _squash(text)
    assert _squash("Kubernetes backend APIs") not in _squash(text)


def test_top_level_help_says_it_binds_loopback_only():
    """Fails if the top-level help stops saying the dashboard binds 127.0.0.1 only."""
    text = cli._build_parser().format_help()
    assert "It binds 127.0.0.1 only." in cli.DESCRIPTION
    assert _squash("It binds 127.0.0.1 only.") in _squash(text)


def test_every_command_has_a_reads_part():
    """Fails if a command has no reads part, or its --help does not show it."""
    choices = _choices()
    assert set(cli.COMMAND_READS) == set(choices)
    for name, subparser in choices.items():
        assert cli.COMMAND_READS[name].startswith("Reads: ")
        assert _squash(cli.COMMAND_READS[name]) in _squash(subparser.format_help())


def test_every_long_running_command_names_ports_and_stop():
    """Fails if serve, forward or up stops naming its ports or how to stop it."""
    assert set(cli.COMMAND_PORTS) <= set(_choices())
    assert set(cli.COMMAND_PORTS) == {"serve", "forward", "up"}
    for name in cli.COMMAND_PORTS:
        text = _help(name)
        assert _squash(cli.COMMAND_PORTS[name]) in text
        assert _squash(cli.COMMAND_STOP) in text
        assert "Ctrl-C" in text


def test_commands_that_exit_name_no_ports_or_stop():
    """Fails if a command that exits claims ports or a way to stop it."""
    for name in set(_choices()) - set(cli.COMMAND_PORTS):
        text = _help(name)
        assert "Ports:" not in text
        assert "Ctrl-C" not in text


def test_help_quotes_the_real_defaults():
    """Fails if a command's help drifts from the settings defaults or drops what it reads."""
    for name in ("serve", "up"):
        assert _squash(f"PORTDECK_PORT (default {DEFAULT_PORT})") in _help(name)
        assert "OpenAPI" in _help(name)
    for name in ("forward", "up"):
        assert "localPort" in _help(name)
        assert "kubeconfig" in _help(name)
    for name in ("services", "serve", "forward", "up"):
        assert _squash(f"PORTDECK_REGISTRY (default {DEFAULT_REGISTRY})") in _help(name)
    assert _squash(str(USER_FILE)) in _help("settings")


def test_no_help_names_a_folder_env():
    """Fails if any command's help names a .env or the current directory."""
    for name in _choices():
        text = _help(name).replace(_squash(str(USER_FILE)), "")
        assert ".env" not in text
        assert "currentdirectory" not in text


def test_each_command_help_exits_0_through_main(capsys):
    """Fails if a command's --help through main does not exit 0 and print its reads part."""
    for name in _choices():
        with pytest.raises(SystemExit) as caught:
            cli.main([name, "--help"])
        assert caught.value.code == 0
        assert _squash(cli.COMMAND_READS[name]) in _squash(capsys.readouterr().out)
