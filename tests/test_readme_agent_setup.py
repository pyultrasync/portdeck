"""The agent skill README.md points at, its How it works picture in light and dark, and its
licence links."""

import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from test_declarations import BRANCH, DECLARED_HOME, SKILL, SKILL_ADDRESS
from test_setup_doc import README

ROOT = Path(__file__).resolve().parents[1]
SKILL_TEXT = (ROOT / SKILL).read_text(encoding="utf-8")
# The skill's companion files, as the released sibling skill carries them.
COMPANIONS = ("README.md", "LICENSE", ".claude-plugin/plugin.json")
# Each hard rule, as words the skill must hold.
RULES = {
    "never a credential": "never enter, copy or read a credential, token, key or kubeconfig secret",
    "never production": "production cluster context",
    "unsure means out": "leave it out and ask",
    "read-only": "read-only",
    "nothing fits": "if nothing fits, say so and change nothing",
}
PICTURES = {
    scheme: f"{DECLARED_HOME}/raw/{BRANCH}/docs/how-it-works-{scheme}.svg"
    for scheme in ("light", "dark")
}


def _flat(text: str) -> str:
    return " ".join(text.split()).lower()


def test_the_readme_names_the_skill_address():
    """Fails if README.md drops the skill's address."""
    assert SKILL_ADDRESS in README.splitlines()


def test_the_skill_file_has_its_frontmatter_and_companions():
    """Fails if the skill lacks its name or description frontmatter or a companion file."""
    head = re.fullmatch(r"---\n(.*?)\n---\n.*", SKILL_TEXT, re.DOTALL)
    assert head
    keys = dict(line.split(": ", 1) for line in head.group(1).splitlines())
    assert keys["name"] == "portdeck"
    assert keys["description"].strip()
    assert keys["license"] == "Apache-2.0"
    folder = (ROOT / SKILL).parent
    assert [name for name in COMPANIONS if not (folder / name).is_file()] == []
    assert (folder / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()


@pytest.mark.parametrize("rule", RULES)
def test_the_skill_carries_each_hard_rule(rule):
    """Fails if the skill drops a credential, production, read-only or no-fit rule."""
    assert RULES[rule] in _flat(SKILL_TEXT)


def test_the_skill_waits_for_the_yes():
    """Fails if the skill stops waiting for the user's yes before installing or changing
    anything."""
    assert "before the user's yes" in _flat(SKILL_TEXT)
    assert "install nothing, write no file and change no setting" in _flat(SKILL_TEXT)


def test_the_skill_shows_only_commands_the_parser_accepts():
    """Fails if the skill shows a portdeck command the parser refuses."""
    from portdeck import cli

    shown = re.findall(r"`portdeck ([a-z]+)(?: [^`]*)?`", SKILL_TEXT)
    assert {"settings", "services", "up", "set", "remove"} <= set(shown)
    choices = cli._build_parser()._subparsers._group_actions[0].choices
    assert set(shown) <= set(choices)


def test_how_it_works_shows_both_pictures_with_a_dark_source():
    """Fails if the How it works picture loses its dark source or a picture file is missing, is not
    SVG or names an outside font or link."""
    assert f'<source media="(prefers-color-scheme: dark)" srcset="{PICTURES["dark"]}">' in README
    assert f'<img src="{PICTURES["light"]}"' in README
    for address in PICTURES.values():
        stored = ROOT / address.removeprefix(f"{DECLARED_HOME}/raw/{BRANCH}/")
        text = stored.read_text(encoding="utf-8")
        assert ElementTree.fromstring(text).tag == "{http://www.w3.org/2000/svg}svg"
        outside = re.findall(r"https?://[^\s\"']+", text)
        assert outside == ["http://www.w3.org/2000/svg"]
        assert "@import" not in text and "href" not in text.replace("url(#a)", "")


def test_the_readme_links_both_licences():
    """Fails if README.md loses either licence link, or the viewer's licence stops being MIT."""
    for name in ("LICENSE", "src/portdeck/viewer/LICENSE"):
        assert f"]({DECLARED_HOME}/blob/{BRANCH}/{name})" in README
    viewer = (ROOT / "src" / "portdeck" / "viewer" / "LICENSE").read_text()
    assert viewer.startswith("MIT License")
