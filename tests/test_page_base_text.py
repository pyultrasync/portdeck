"""Every portdeck element outside the API viewer carries the page font, size, line height and text colour; the shell covers the window."""

import pytest
from page_harness import page_tree

from portdeck.proxy import (
    DISCOVERY_HEAD,
    FONT_STACK,
    NARROW_OPEN,
    PAGE_FONT,
    PAGE_STYLE,
    PAGE_TEXT,
    PANEL_LINES_STYLE,
    PRESS_PROBING_OFF_LINE,
    RAIL_STYLE,
    VIEWER_HEADING,
    _page,
)

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
TEXT_SELECTORS = (
    "#portdeck-viewer-empty",
    "#portdeck-discovery-empty",
    "#portdeck-press-off",
)
BOX = (".portdeck-panel > section", "#portdeck-rail")
ANCESTORS = ("#portdeck-shell", "#portdeck-shell > .portdeck-panel")
NON_INHERITED = frozenset({
    "display", "flex-wrap", "align-items", "align-content", "gap", "flex", "min-width",
    "position", "top", "left", "width", "min-height", "box-sizing", "padding",
    "background-color",
})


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


def test_text_rule_names_exactly_the_outside_lines():
    rules = _rules(PAGE_TEXT)
    assert set(rules) == set(TEXT_SELECTORS)
    for selector in TEXT_SELECTORS:
        assert rules[selector] == {
            "font-family": FONT_STACK,
            "font-size": "15px",
            "line-height": "1.5",
            "color": "var(--portdeck-text)",
        }


def test_probing_off_line_takes_the_page_text():
    assert 'id="portdeck-press-off"' in PRESS_PROBING_OFF_LINE
    rule = _rules(PAGE_TEXT)["#portdeck-press-off"]
    assert rule["font-family"] == FONT_STACK
    assert rule["font-size"] == "15px"
    assert rule["line-height"] == "1.5"
    assert rule["color"] == "var(--portdeck-text)"


@pytest.mark.parametrize("selector", BOX)
def test_sections_and_rail_take_size_and_line_height(selector):
    rule = _rules(PAGE_FONT)[selector]
    assert rule["font-family"] == FONT_STACK
    assert rule["font-size"] == "15px"
    assert rule["line-height"] == "1.5"
    for scheme in ("light", "dark"):
        assert _rules(_scheme(scheme))[selector]["color"] == "var(--portdeck-text)"


@pytest.mark.parametrize("scheme", ("light", "dark"))
def test_each_scheme_defines_text_and_background_on_shell(scheme):
    shell = _rules(_scheme(scheme))["#portdeck-shell"]
    assert "--portdeck-text" in shell
    assert shell["background-color"] == "var(--portdeck-bg)"


def test_text_rule_sits_outside_both_schemes():
    assert PAGE_STYLE.count(PAGE_TEXT) == 1
    assert (
        PAGE_STYLE.index(DARK_OPEN) < PAGE_STYLE.index(PAGE_TEXT) < PAGE_STYLE.index(NARROW_OPEN)
    )
    assert PAGE_TEXT.strip() not in _scheme("light")
    assert PAGE_TEXT.strip() not in _scheme("dark")


def test_shell_covers_the_window():
    shell = _rules(RAIL_STYLE)["#portdeck-shell"]
    assert shell["position"] == "absolute"
    assert shell["top"] == "0"
    assert shell["left"] == "0"
    assert shell["width"] == "100%"
    assert shell["min-height"] == "100vh"
    assert shell["box-sizing"] == "border-box"
    assert shell["align-content"] == "flex-start"


def test_viewer_ancestors_declare_no_inherited_property():
    seen = 0
    for raw in PAGE_STYLE.splitlines():
        line = raw.strip()
        if not line or line.startswith(("@", "}", "<")):
            continue
        selectors, declarations = line.split(" { ", 1)
        declarations = declarations.removesuffix(" }").removesuffix(";")
        pairs = dict(pair.split(": ", 1) for pair in declarations.split("; "))
        for selector in selectors.split(", "):
            if selector not in ANCESTORS:
                continue
            seen += 1
            for key in pairs:
                assert key in NON_INHERITED or key.startswith("--portdeck-"), (selector, key)
    assert seen >= 4


@pytest.mark.parametrize("banned", ("@font-face", "url(", "@import"))
def test_no_web_font(banned):
    assert banned not in PAGE_TEXT
    assert banned not in PAGE_FONT


PANEL_LINES = {
    "#portdeck-viewer-heading": {
        "font-family": FONT_STACK,
        "font-size": "1.05rem",
        "font-weight": "650",
        "color": "var(--portdeck-text)",
    },
    "#portdeck-discovery-heading": {
        "font-family": FONT_STACK,
        "color": "var(--portdeck-text)",
    },
    "#portdeck-discovery-intro": {
        "font-family": FONT_STACK,
        "font-size": "15px",
        "line-height": "1.5",
        "color": "var(--portdeck-muted)",
    },
}
PAGE_VARIANTS = (
    {"live": None},
    {"live": {}},
    {
        "live": {},
        "listing": ("invented-ctx-east",),
        "add": True,
        "probe": True,
        "gated": True,
        "refusing": True,
    },
    {"live": {}, "listing": ("invented-ctx-east",)},
    {"live": None, "listing": ("invented-ctx-east",), "add": True, "gated": True, "refusing": True},
)


def test_panel_lines_rule_names_exactly_the_three_lines():
    rules = _rules(PANEL_LINES_STYLE)
    assert rules == PANEL_LINES
    for rule in rules.values():
        assert rule["font-family"].split(", ")[-1] == "sans-serif"


@pytest.mark.parametrize("scheme", ("light", "dark"))
def test_panel_line_colours_come_from_each_scheme(scheme):
    shell = _rules(_scheme(scheme))["#portdeck-shell"]
    for rule in _rules(PANEL_LINES_STYLE).values():
        assert rule["color"].removeprefix("var(").removesuffix(")") in shell


def test_viewer_heading_uses_the_mockup_sub_heading_size():
    rules = _rules(PANEL_LINES_STYLE)
    name = _rules(RAIL_STYLE)["#portdeck-rail > h1"]
    heading = rules["#portdeck-viewer-heading"]
    assert heading["font-size"] == name["font-size"]
    assert heading["font-weight"] == name["font-weight"]
    assert rules["#portdeck-discovery-intro"]["color"] == "var(--portdeck-muted)"


def test_panel_lines_rule_sits_outside_both_schemes():
    assert PAGE_STYLE.count(PANEL_LINES_STYLE) == 1
    assert (
        PAGE_STYLE.index(DARK_OPEN)
        < PAGE_STYLE.index(PANEL_LINES_STYLE)
        < PAGE_STYLE.index(NARROW_OPEN)
    )
    assert PANEL_LINES_STYLE.strip() not in _scheme("light")
    assert PANEL_LINES_STYLE.strip() not in _scheme("dark")


def test_wording_and_heading_level_unchanged():
    assert VIEWER_HEADING == '<h2 id="portdeck-viewer-heading">API viewer</h2>\n'
    assert DISCOVERY_HEAD == (
        '<h2 id="portdeck-discovery-heading">Discovery</h2>\n'
        '<div id="portdeck-discovery-intro">'
        "Find services in a cluster and add them to portdeck services.</div>\n"
    )


def _elements(node):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def test_every_loose_panel_line_has_its_own_text_rule():
    styled = set(_rules(PAGE_TEXT)) | set(PANEL_LINES)
    seen = set()
    for options in PAGE_VARIANTS:
        page = _page(
            "invented-page-token-" + "0" * 23,
            (),
            "127.0.0.1:9123",
            end_leftovers=False,
            **options,
        )
        panels = [
            e for e in _elements(page_tree(page)) if e["attrs"].get("class") == "portdeck-panel"
        ]
        assert len(panels) == 2
        for panel in panels:
            for child in panel["children"]:
                if not isinstance(child, dict) or child["tag"] in ("section", "script"):
                    continue
                line_id = child["attrs"].get("id")
                if line_id == "app":
                    continue
                assert f"#{line_id}" in styled, (child["tag"], line_id)
                seen.add(line_id)
    assert seen == {
        "portdeck-viewer-heading",
        "portdeck-viewer-empty",
        "portdeck-discovery-heading",
        "portdeck-discovery-intro",
        "portdeck-discovery-empty",
        "portdeck-press-off",
    }
