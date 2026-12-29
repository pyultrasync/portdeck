"""The rail's desktop look: a fixed full-height column, 13.5rem open and 3rem hidden, muted tab
rows, an accent-barred selected tab and a small muted last line."""

from portdeck.proxy import (
    PAGE_STYLE,
    RAIL_CLOSED,
    RAIL_NARROW,
    RAIL_STYLE,
    SHELL_CLOSED,
    TAB_COUNT_CLASS,
    _rail,
)

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"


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


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    return PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]


def test_rail_is_a_fixed_full_height_column():
    r = _rules(RAIL_STYLE)["#portdeck-rail"]
    assert r["position"] == "fixed"
    assert r["top"] == r["bottom"] == r["left"] == "0"
    assert r["height"] == "100vh"
    assert r["width"] == "13.5rem"


def test_floating_card_declarations_are_gone():
    r = _rules(RAIL_STYLE)["#portdeck-rail"]
    for key in ("border-radius", "box-shadow", "margin", "flex", "max-width"):
        assert key not in r
    assert "#portdeck-rail > div" not in _rules(RAIL_STYLE)


def test_hidden_rail_is_narrow_and_shows_only_the_toggle():
    rules = _rules(RAIL_STYLE)
    assert RAIL_CLOSED == '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])'
    assert rules[RAIL_CLOSED] == {"width": "3rem"}
    assert rules[RAIL_CLOSED + " > #portdeck-rail-body"] == {"display": "none"}
    assert "display" not in rules[RAIL_CLOSED + " > h1"]
    assert _rail(0).startswith(
        '<div id="portdeck-rail">\n'
        '<button type="button" id="portdeck-rail-toggle" aria-expanded="true"'
    )


def test_content_is_offset_by_the_rail_width():
    rules = _rules(RAIL_STYLE)
    assert rules["#portdeck-shell"]["padding"] == "1em 1em 1em calc(13.5rem + 1em)"
    assert SHELL_CLOSED == '#portdeck-shell:has(#portdeck-rail-toggle[aria-expanded="false"])'
    assert rules[SHELL_CLOSED] == {"padding": "1em 1em 1em calc(3rem + 1em)"}


def test_tab_rows_are_full_width_and_muted():
    rules = _rules(RAIL_STYLE)
    t = rules['#portdeck-rail [role="tab"]']
    assert t["display"] == "block"
    assert t["width"] == "100%"
    assert t["color"] == "var(--portdeck-muted)"
    assert t["border-width"] == "0 0 0 3px"
    s = rules['#portdeck-rail button[aria-selected="true"]']
    assert s["background-color"] == "var(--portdeck-accent-fill)"
    assert s["border-left-color"] == "var(--portdeck-accent)"
    assert "#portdeck-rail ." + TAB_COUNT_CLASS in rules


def test_last_line_is_small_and_muted():
    rules = _rules(RAIL_STYLE)
    f = rules["#portdeck-rail footer"]
    assert f["font-size"] == "0.8em"
    assert f["color"] == "var(--portdeck-muted)"
    assert _rail(0).endswith("</footer>\n</div>\n</div>\n")


def test_rail_colours_reuse_the_palette():
    light = _rules(_scheme("light"))["#portdeck-shell"]
    for text in (RAIL_STYLE, RAIL_NARROW):
        for part in text.split("var(")[1:]:
            assert part.split(")", 1)[0] in light
