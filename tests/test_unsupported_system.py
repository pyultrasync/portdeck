"""On a system other than macOS and Linux every command prints one plain line and exits 2, and
README.md's requirements name the same systems."""

import argparse
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from portdeck import cli

ROOT = Path(__file__).resolve().parents[1]
RUNS_ON = "portdeck runs on macOS and Linux"
REFUSAL = f"portdeck: unsupported system; {RUNS_ON}\n"
# Starts the installed command's entry point as Windows would.
CHILD = """
import pkgutil, sys

entry, *sys.argv[1:] = sys.argv[1:]
for name in ("fcntl", "grp", "pwd", "resource", "termios"):
    sys.modules[name] = None
sys.platform = "win32"
sys.exit(pkgutil.resolve_name(entry)())
"""


def _commands() -> list[str]:
    """The subcommand names the live parser accepts."""
    (action,) = [
        a for a in cli._build_parser()._actions if isinstance(a, argparse._SubParsersAction)
    ]
    return list(action.choices)


@pytest.mark.parametrize("argument", [*_commands(), "--version"])
def test_an_unsupported_system_is_refused_in_one_line(argument, tmp_path):
    """Fails if a command on another system does anything but print one line and exit 2."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    entry = project["scripts"]["portdeck"]
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src")}
    done = subprocess.run(
        [sys.executable, "-c", CHILD, entry, argument],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=50,
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (2, "", REFUSAL)


def test_the_readme_requirements_name_the_supported_systems():
    """Fails if README.md's requirements stop naming the systems portdeck runs on."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    requirements = readme.split("## Requirements and install\n", 1)[1].split("\n## ", 1)[0]
    assert f"{RUNS_ON}." in requirements
