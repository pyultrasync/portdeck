"""portdeck's release version is stated by hand once, in src/portdeck/__init__.py, the package
description names every place an API can run, and every address of portdeck's repository is its
public home page or under it."""

import ast
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from portdeck import __version__

ROOT = Path(__file__).resolve().parents[1]
VERSION_SOURCE = "src/portdeck/__init__.py"

# The one statement of the expected address in the tests; every other one is derived from it.
HOME_PAGE = "https://github.com/pyultrasync/portdeck"
ISSUES = f"{HOME_PAGE}/issues"
# With the issues page, the only address outside the repository's files the README links to.
UV_DOCS = "https://docs.astral.sh/uv/"
# The home page the package metadata declares; the README checks admit only what is under it.
DECLARED_HOME = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["urls"]["Homepage"]
# The one statement of the branch the README's addresses name.
BRANCH = "main"
# The README's mark and its family badge, light and dark, above its title, and its demo picture:
# each one's path here, and the address that serves its bytes.
MARK = "docs/portdeck-mark.png"
MARK_ADDRESS = f"{HOME_PAGE}/raw/{BRANCH}/{MARK}"
BADGE_LIGHT = "docs/family-badge-light.png"
BADGE_LIGHT_ADDRESS = f"{HOME_PAGE}/raw/{BRANCH}/{BADGE_LIGHT}"
BADGE_DARK = "docs/family-badge-dark.png"
BADGE_DARK_ADDRESS = f"{HOME_PAGE}/raw/{BRANCH}/{BADGE_DARK}"
PICTURE = "docs/readme-demo.png"
PICTURE_ADDRESS = f"{HOME_PAGE}/raw/{BRANCH}/{PICTURE}"
# The agent skill the README's setup prompt points at, and the one raw file address that serves it.
SKILL = ".claude/skills/portdeck/SKILL.md"
SKILL_ADDRESS = f"https://raw.githubusercontent.com/pyultrasync/portdeck/{BRANCH}/{SKILL}"
# A GitHub address, in any spelling, of a repository whose name starts with portdeck.
REPOSITORY = re.compile(
    r"(?:\w+://)?(?:\w+@)?(?:\w+\.)*github(?:usercontent)?\.com[/:]"
    r"[\w.-]+/portdeck[\w./?#=&%@:+~-]*",
    re.IGNORECASE,
)


def _dotted(node: ast.expr) -> str | None:
    target = node.func if isinstance(node, ast.Call) else node
    parts = []
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if isinstance(target, ast.Name) and parts:
        return ".".join([target.id, *reversed(parts)])
    return None


def test_the_package_description_names_every_place_an_api_can_run():
    """Fails if the one-line package description narrows, such as to Kubernetes APIs only."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    for place in ("this machine", "a remote host", "a Kubernetes cluster"):
        assert place in project["description"], place


def _hand_written() -> dict[str, str]:
    """{path: text} of the manifest, the package's modules and the documents."""
    paths = [ROOT / "pyproject.toml", ROOT / "README.md"]
    paths += [*(ROOT / "src").rglob("*.py"), *(ROOT / "docs").glob("*.md")]
    return {path.relative_to(ROOT).as_posix(): path.read_text() for path in paths}


def _version_statements(texts: dict[str, str]) -> list[str]:
    """The path of each statement of portdeck's version: a [project] version key, a Python string
    holding the release as a word, or a document line naming both portdeck and the release."""
    found = []
    for path, text in texts.items():
        if path == "pyproject.toml":
            found += [path for key in tomllib.loads(text)["project"] if key == "version"]
        elif path.endswith(".py"):
            strings = [n.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant)]
            found += [path for s in strings if isinstance(s, str) and __version__ in s.split()]
        else:
            for line in text.lower().splitlines():
                words = {w.strip(".").removeprefix("v") for w in re.findall(r"[\w.]+", line)}
                found += [path] if {"portdeck", __version__} <= words else []
    return sorted(found)


def test_the_release_version_is_stated_once():
    """Fails if a second place states portdeck's version, or its one source stops stating it."""
    assert _version_statements(_hand_written()) == [VERSION_SOURCE]


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        ("pyproject.toml", "[project]\n", f'[project]\nversion = "{__version__}"\n'),
        ("src/portdeck/cli.py", "\nimport argparse\n", f'\nVERSION = "{__version__}"\n'),
        ("README.md", "\n", f"\nThis is portdeck v{__version__}.\n"),
    ],
)
def test_the_check_fails_on_a_second_statement(path, old, new):
    """Fails if a second statement in the manifest, a module or a document goes unnoticed."""
    texts = _hand_written()
    texts[path] = texts[path].replace(old, new, 1)
    assert _version_statements(texts) == sorted([VERSION_SOURCE, path])


def _strays(texts: dict[str, str]) -> list[str]:
    """"path: address" of each portdeck repository address that is not HOME_PAGE, under it or
    SKILL_ADDRESS."""
    found = []
    for path, text in texts.items():
        for match in REPOSITORY.findall(text):
            address = match.rstrip(".:?")
            if address in (HOME_PAGE, SKILL_ADDRESS):
                continue
            if not address.startswith((f"{HOME_PAGE}/", f"{HOME_PAGE}#")):
                found.append(f"{path}: {address}")
    return found


def test_every_repository_address_is_the_home_page_or_under_it():
    """Fails, naming the file and the address, if a tracked file outside tests/, the third-party
    viewer, the README's image files and the skill's logo names another address for portdeck's repository."""
    images = [f":!{path}" for path in (MARK, BADGE_LIGHT, BADGE_DARK, PICTURE)]
    left_out = [":!tests", ":!src/portdeck/viewer", ":!.claude/skills/portdeck/logo.png", *images]
    listing = ["git", "ls-files", "-z", "--", ".", *left_out]
    done = subprocess.run(listing, cwd=ROOT, capture_output=True, text=True, check=True)
    paths = done.stdout.split("\0")[:-1]
    assert {"README.md", "docs/SETUP.md", "pyproject.toml", VERSION_SOURCE} <= set(paths)
    assert _strays({path: (ROOT / path).read_text(encoding="utf-8") for path in paths}) == []


@pytest.mark.parametrize(
    "address",
    [
        HOME_PAGE.replace("/pyultrasync/", "/someone-else/"),
        f"{HOME_PAGE}-old",
        f"{HOME_PAGE}-old/issues",
        f"{HOME_PAGE}.git",
        HOME_PAGE.replace("https:", "http:"),
        HOME_PAGE.replace("https://github.com/", "git@github.com:") + ".git",
        HOME_PAGE.replace("https://", "ssh://git@"),
        HOME_PAGE.replace("github.com", "raw.githubusercontent.com") + f"/{BRANCH}/a.png",
    ],
)
def test_the_address_check_names_a_stray_address(address):
    """Fails if another owner, a look-alike name or another spelling of the address passes."""
    assert _strays({"README.md": f"See [it]({address})."}) == [f"README.md: {address}"]


def test_the_address_check_reads_an_install_command():
    """Fails if a git+https address of another owner passes, or one of the home page does not."""
    other = HOME_PAGE.replace("/pyultrasync/", "/someone-else/")
    texts = {"a.md": f"uv tool install git+{HOME_PAGE}", "b.md": f"uv tool install git+{other}"}
    assert _strays(texts) == [f"b.md: {other}"]


@pytest.mark.parametrize("address", [HOME_PAGE, ISSUES, f"{HOME_PAGE}#install"])
@pytest.mark.parametrize("text", ["{}", "See {}.", "[it]({})", '"{}"', "<{}>", "`{}`, then"])
def test_the_address_check_accepts_the_home_page_and_addresses_under_it(address, text):
    """Fails if the home page or an address under it is refused, bare or inside a document."""
    assert _strays({"README.md": text.format(address)}) == []
