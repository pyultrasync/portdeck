"""Settings the source reads, found by scanning it, must equal the settings each template lists."""

import ast
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path

from portdeck.settings import Settings, _local_values

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "portdeck"
PREFIX = "PORTDECK_"
READ_CALLS = ("get", "getenv")


def _key(node: ast.expr) -> str | None:
    if type(node) is ast.Constant and type(node.value) is str and node.value.startswith(PREFIX):
        return node.value
    return None


def settings_read(sources: Mapping[str, str]) -> set[str]:
    found: set[str | None] = set()
    for text in sources.values():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call) and node.args:
                func = node.func
                if (isinstance(func, ast.Attribute) and func.attr in READ_CALLS) or (
                    isinstance(func, ast.Name) and func.id in READ_CALLS
                ):
                    found.add(_key(node.args[0]))
            elif isinstance(node, ast.Subscript):
                found.add(_key(node.slice))
    found.discard(None)
    return {name for name in found if name is not None}


def settings_listed(template: Path) -> set[str]:
    commented = set()
    for line in template.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            key, sep, _ = line[2:].partition("=")
            if sep and key.isidentifier() and key.startswith(PREFIX):
                commented.add(key)
    return set(_local_values(template)) | commented


def drift(sources: Mapping[str, str], template: Path) -> dict[str, list[str]]:
    read = settings_read(sources)
    listed = settings_listed(template)
    return {
        "read but not listed": sorted(read - listed),
        "listed but not read": sorted(listed - read),
    }


def _sources() -> dict[str, str]:
    return {
        str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in sorted(SOURCE.rglob("*.py"))
    }


def _templates() -> list[Path]:
    return sorted(ROOT.glob("*.example"))


def test_every_template_lists_exactly_the_settings_the_source_reads():
    """Fails if a template lists a setting nothing reads, or omits one the source reads."""
    templates = _templates()
    assert ROOT / ".env.example" in templates
    for template in templates:
        assert drift(_sources(), template) == {
            "read but not listed": [],
            "listed but not read": [],
        }, template.name


def test_the_scan_finds_one_read_per_settings_field():
    """Fails if the scan under-reports reads relative to the Settings fields."""
    assert len(settings_read(_sources())) == len(fields(Settings))


def test_a_read_setting_missing_from_the_template_is_reported(tmp_path):
    """Fails if a setting the source reads but the template omits goes unreported."""
    template = tmp_path / "t.example"
    template.write_text("# comment\nPORTDECK_ALPHA=\n", encoding="utf-8")
    sources = {"a.py": "env.get('PORTDECK_ALPHA', '')\nenv.get('PORTDECK_BETA', '')\n"}
    assert drift(sources, template) == {
        "read but not listed": ["PORTDECK_BETA"],
        "listed but not read": [],
    }


def test_a_listed_setting_nothing_reads_is_reported(tmp_path):
    """Fails if a template setting that nothing reads goes unreported."""
    template = tmp_path / "t.example"
    template.write_text("PORTDECK_ALPHA=\nPORTDECK_GAMMA=  # unused\n", encoding="utf-8")
    sources = {"a.py": "env.get('PORTDECK_ALPHA', '')\n"}
    assert drift(sources, template) == {
        "read but not listed": [],
        "listed but not read": ["PORTDECK_GAMMA"],
    }


def test_the_scan_covers_every_read_form():
    """Fails if the scan misses a read form or counts a non-read as a read."""
    sources = {
        "a.py": (
            "import os\n"
            "os.environ['PORTDECK_A']\n"
            "os.environ.get('PORTDECK_B')\n"
            "os.getenv('PORTDECK_C')\n"
            "env['PORTDECK_D']\n"
            "env.get('PORTDECK_E', '')\n"
            "d.get('other')\n"
            "f('PORTDECK_F')\n"
        )
    }
    assert settings_read(sources) == {
        "PORTDECK_A",
        "PORTDECK_B",
        "PORTDECK_C",
        "PORTDECK_D",
        "PORTDECK_E",
    }


def test_a_key_with_a_trailing_comment_and_blank_value_is_listed(tmp_path):
    """Fails if a template key with a trailing comment or blank value is not listed."""
    template = tmp_path / "t.example"
    template.write_text(
        "# own-line comment\n\nPORTDECK_ALPHA=  # comment\nPORTDECK_BETA=\n", encoding="utf-8"
    )
    assert settings_listed(template) == {"PORTDECK_ALPHA", "PORTDECK_BETA"}
