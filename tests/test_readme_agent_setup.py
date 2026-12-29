"""README.md's agent setup prompt and the skill it points at, its How it works picture in light
and dark, its When you do not need it list and its closing Licence section."""

import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from test_declarations import BRANCH, DECLARED_HOME, SKILL, SKILL_ADDRESS
from test_setup_doc import README, _blocks, _section

ROOT = Path(__file__).resolve().parents[1]
SKILL_TEXT = (ROOT / SKILL).read_text(encoding="utf-8")
AGENT = "Set it up with your AI coding agent"
# The skill's companion files, as the released sibling skill carries them.
COMPANIONS = ("README.md", "LICENSE", ".claude-plugin/plugin.json")
# Each hard rule, as words both the prompt and the skill must hold.
RULES = {
    "never a credential": "never enter, copy or read a credential, token, key or kubeconfig secret",
    "never production": "production cluster context",
    "unsure means out": "leave it out and ask",
    "read-only": "read-only",
    "nothing fits": "if nothing fits, say so and change nothing",
}
WAIT = {"prompt": "change nothing before my yes", "skill": "before the user's yes"}
PICTURES = {
    scheme: f"{DECLARED_HOME}/raw/{BRANCH}/docs/how-it-works-{scheme}.svg"
    for scheme in ("light", "dark")
}


def _prompt() -> str:
    """The one text block of the agent setup section."""
    (block,) = _blocks(_section(README, AGENT), "text")
    return block


def _flat(text: str) -> str:
    return " ".join(text.split()).lower()


def test_the_prompt_names_the_skill_address_and_stops_without_it():
    """Fails if the prompt drops the skill's address or the stop when it cannot be read."""
    prompt = _prompt()
    assert prompt.splitlines()[1] == SKILL_ADDRESS
    assert "If you cannot read it, stop." in prompt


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
def test_the_prompt_and_the_skill_carry_each_hard_rule(rule):
    """Fails if the prompt or the skill drops a credential, production, read-only or no-fit rule."""
    assert RULES[rule] in _flat(_prompt())
    assert RULES[rule] in _flat(SKILL_TEXT)


def test_the_prompt_and_the_skill_wait_for_the_yes():
    """Fails if either stops waiting for the reader's yes before installing or changing anything."""
    assert WAIT["prompt"] in _flat(_prompt())
    assert WAIT["skill"] in _flat(SKILL_TEXT)
    assert "install nothing, write no file and change no setting" in _flat(SKILL_TEXT)


def test_the_skill_shows_only_commands_the_parser_accepts():
    """Fails if the skill shows a portdeck command the parser refuses."""
    from portdeck import cli

    shown = re.findall(r"`portdeck ([a-z]+)(?: [^`]*)?`", SKILL_TEXT)
    assert {"settings", "services", "up", "set", "remove"} <= set(shown)
    choices = cli._build_parser()._subparsers._group_actions[0].choices
    assert set(shown) <= set(choices)


def test_how_it_works_shows_both_pictures_with_a_dark_source():
    """Fails if the section's picture loses its dark source or a picture file is missing, is not
    SVG or names an outside font or link."""
    section = _section(README, "How it works")
    assert (
        f'<source media="(prefers-color-scheme: dark)" srcset="{PICTURES["dark"]}">' in section
    )
    assert f'<img src="{PICTURES["light"]}" width="940" alt="' in section
    for address in PICTURES.values():
        stored = ROOT / address.removeprefix(f"{DECLARED_HOME}/raw/{BRANCH}/")
        text = stored.read_text(encoding="utf-8")
        assert ElementTree.fromstring(text).tag == "{http://www.w3.org/2000/svg}svg"
        outside = re.findall(r"https?://[^\s\"']+", text)
        assert outside == ["http://www.w3.org/2000/svg"]
        assert "@import" not in text and "href" not in text.replace("url(#a)", "")


def test_the_licence_section_closes_the_readme():
    """Fails if Licence is not the last section or loses either licence link, or the viewer's
    licence stops being MIT."""
    closing = README.rsplit("\n## ", 1)[1]
    assert closing.startswith("Licence\n")
    assert "Apache-2.0" in closing and "MIT" in closing
    for name in ("LICENSE", "src/portdeck/viewer/LICENSE"):
        assert f"]({DECLARED_HOME}/blob/{BRANCH}/{name})" in closing
    viewer = (ROOT / "src" / "portdeck" / "viewer" / "LICENSE").read_text()
    assert viewer.startswith("MIT License")


def test_the_not_needed_list_names_the_systems_portdeck_refuses():
    """Fails if the When you do not need it list drops Windows or the code stops refusing it."""
    section = _section(README, "When you do not need it")
    assert "portdeck runs on macOS and Linux only" in section
    assert 'sys.platform not in ("darwin", "linux")' in (ROOT / "src/portdeck/cli.py").read_text()
