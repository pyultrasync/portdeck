"""The page's palette, system font, card sections, hover tints and amber banner."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    BANNER_CLASS,
    NARROW_OPEN,
    PAGE_FONT,
    PAGE_SPACING,
    PAGE_STYLE,
    RAIL_STYLE,
    TOOLBAR_STYLE,
    build_app,
)
from portdeck.settings import Settings

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
LIGHT = {
    "bg": "#f6f7f9",
    "surface": "#ffffff",
    "rail": "#eef0f3",
    "text": "#1b1f24",
    "muted": "#5c6670",
    "border": "#d9dde2",
    "accent": "#2f6f9f",
    "accent-fill": "#e3eef7",
    "hover": "#e6e9ed",
    "on": "#1a7f37",
    "off": "#8a939c",
    "warn": "#9a6700",
    "bad": "#b42318",
    "warn-fill": "#fff8e6",
    "warn-border": "#ecd9a4",
    "tag": "#eef0f3",
}
DARK = {
    "bg": "#15181c",
    "surface": "#1d2126",
    "rail": "#191c21",
    "text": "#e6e9ec",
    "muted": "#9aa4ae",
    "border": "#343a42",
    "accent": "#6aa9d8",
    "accent-fill": "#1f3445",
    "hover": "#262b31",
    "on": "#3fb950",
    "off": "#7d8590",
    "warn": "#d4a72c",
    "bad": "#f47067",
    "warn-fill": "#2b2414",
    "warn-border": "#5a4a1f",
    "tag": "#2a2f36",
}
BANNER_LIGHT = {
    "color": "var(--portdeck-text)", "background-color": "#fff8e6", "border-color": "#ecd9a4"
}
BANNER_DARK = {
    "color": "var(--portdeck-text)", "background-color": "#2b2414", "border-color": "#5a4a1f"
}
PALETTES = {"light": LIGHT, "dark": DARK}
BANNERS = {"light": BANNER_LIGHT, "dark": BANNER_DARK}
SECTION = ".portdeck-panel > section"


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    return PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]


def _rules(text: str) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("@", "}", "<")):
            continue
        selectors, declarations = line.split(" { ", 1)
        declarations = declarations.removesuffix(" }").removesuffix(";")
        pairs = dict(pair.split(": ", 1) for pair in declarations.split("; "))
        for selector in selectors.split(", "):
            rules[selector] = pairs
    return rules


def _radius(rule: dict[str, str]) -> int:
    return int(rule["border-radius"].removesuffix("px"))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_each_scheme_declares_its_palette_on_the_wrapper(scheme: str) -> None:
    expected = {"--portdeck-" + k: v for k, v in PALETTES[scheme].items()} | {
        "background-color": "var(--portdeck-bg)"
    }
    assert _rules(_scheme(scheme))["#portdeck-shell"] == expected


def test_the_served_page_carries_every_palette_value() -> None:
    app = build_app((), Settings(port=9123, registry_path=Path("/nonexistent")))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    text = client.get("/").text
    assert text.count(PAGE_STYLE) == 1
    values = list(LIGHT.values()) + list(DARK.values())
    assert len(values) == 32
    for value in values:
        assert value in text


def test_the_wrapper_sets_no_inherited_look() -> None:
    for scheme in ("light", "dark"):
        for key in _rules(_scheme(scheme))["#portdeck-shell"]:
            assert key.startswith("--portdeck-") or key == "background-color"


def test_the_font_is_a_local_system_stack() -> None:
    assert PAGE_STYLE.count(PAGE_FONT) == 1
    assert PAGE_STYLE.index(DARK_OPEN) < PAGE_STYLE.index(PAGE_FONT)
    assert PAGE_STYLE.index(PAGE_FONT) < PAGE_STYLE.index(PAGE_SPACING)
    assert PAGE_STYLE.index(PAGE_SPACING) < PAGE_STYLE.index(NARROW_OPEN)
    rules = _rules(PAGE_FONT)
    assert set(rules) == {SECTION, "#portdeck-rail"}
    for rule in rules.values():
        stack = rule["font-family"].split(", ")
        assert stack[0] == "system-ui"
        assert stack[-1] == "sans-serif"
    for banned in ("@font-face", "url(", "@import"):
        assert banned not in PAGE_FONT


def test_no_rule_targets_body_html_or_root() -> None:
    for raw in PAGE_STYLE.splitlines():
        line = raw.strip()
        if " { " not in line or line.startswith("@"):
            continue
        for selector in line.split(" { ", 1)[0].split(", "):
            for token in selector.split():
                assert token not in {"body", "html", ":root"}
                assert not token.startswith(":root")


def test_sections_and_tables_are_cards() -> None:
    spacing = _rules(PAGE_SPACING)
    for selector in (SECTION, SECTION + " table"):
        rule = spacing[selector]
        assert rule["border-width"] == "1px"
        assert rule["border-style"] == "solid"
        assert 6 <= _radius(rule) <= 10
        for scheme in ("light", "dark"):
            coloured = _rules(_scheme(scheme))[selector]
            assert coloured["background-color"] == "var(--portdeck-surface)"
            assert coloured["border-color"] == "var(--portdeck-border)"


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_rows_tint_on_hover(scheme: str) -> None:
    rule = _rules(_scheme(scheme))[SECTION + " tbody tr:hover > td"]
    assert rule == {"background-color": "var(--portdeck-hover)"}


def test_controls_are_rounded_with_a_hover_tint() -> None:
    spacing = _rules(PAGE_SPACING)
    for control in ("input", "select", "textarea", "button"):
        assert 6 <= _radius(spacing[SECTION + " " + control]) <= 10
    assert 6 <= _radius(_rules(RAIL_STYLE)["#portdeck-rail button"]) <= 10
    for scheme in ("light", "dark"):
        rules = _rules(_scheme(scheme))
        for selector in (SECTION + " button:hover", "#portdeck-rail button:hover"):
            assert rules[selector] == {"background-color": "var(--portdeck-hover)"}


def test_the_banner_is_an_amber_box_with_normal_text() -> None:
    for scheme in ("light", "dark"):
        assert _rules(_scheme(scheme))[SECTION + " ." + BANNER_CLASS] == BANNERS[scheme]
    rule = _rules(TOOLBAR_STYLE)["#portdeck-catalog ." + BANNER_CLASS]
    assert rule["border-width"] == "1px"
    assert 6 <= _radius(rule) <= 10
    assert "font-weight" not in rule
