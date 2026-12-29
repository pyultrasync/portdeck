"""The rail's top line: the toggle and the small portdeck name side by side, per the approved
mockup."""

from portdeck.proxy import (
    NARROW_OPEN,
    PAGE_STYLE,
    RAIL_BODY_ID,
    RAIL_CLOSED,
    RAIL_HEADING,
    RAIL_NARROW,
    RAIL_SCRIPT,
    RAIL_STYLE,
    RAIL_TOGGLE_ID,
    _rail,
)

NAME = "#portdeck-rail > h1"
HIDDEN_NAME = RAIL_CLOSED + " > h1"
HIDDEN_BODY = RAIL_CLOSED + " > #" + RAIL_BODY_ID
RULE = (
    "#portdeck-rail > h1 { display: inline-block; vertical-align: middle; margin: 0 0 0 0.5rem; "
    "font-size: 1.05rem; font-weight: 650; }\n"
)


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


def test_name_sits_on_the_toggle_line() -> None:
    r = _rules(RAIL_STYLE)[NAME]
    assert r["display"] == "inline-block"
    assert r["vertical-align"] == "middle"
    assert r["margin"] == "0 0 0 0.5rem"
    assert [s for s in _rules(RAIL_STYLE) if "h1" in s] == [HIDDEN_NAME, NAME]


def test_name_uses_the_mockup_size_and_weight() -> None:
    r = _rules(RAIL_STYLE)[NAME]
    assert r["font-size"] == "1.05rem"
    assert r["font-weight"] == "650"


def test_markup_order_is_unchanged() -> None:
    assert RAIL_HEADING == "<h1>portdeck</h1>\n"
    rail = _rail(0)
    assert rail.count("<h1") == 1
    assert rail.index(f'id="{RAIL_TOGGLE_ID}"') < rail.index(RAIL_HEADING)
    assert rail.split("</button>\n", 1)[1].startswith(RAIL_HEADING)


def test_hidden_rail_hides_the_name_from_sight_only() -> None:
    rules = _rules(RAIL_STYLE)
    assert rules[HIDDEN_NAME] == {
        "position": "absolute", "width": "1px", "height": "1px", "margin": "0",
        "overflow": "hidden", "clip-path": "inset(50%)", "white-space": "nowrap",
    }
    assert "display" not in rules[HIDDEN_NAME]
    assert "visibility" not in rules[HIDDEN_NAME]
    assert "visibility" not in RAIL_STYLE
    assert RAIL_HEADING == "<h1>portdeck</h1>\n"
    assert "h1" not in RAIL_SCRIPT


def test_hidden_rail_removes_everything_else_but_the_toggle() -> None:
    rules = _rules(RAIL_STYLE)
    closed = [s for s in rules if s.startswith(RAIL_CLOSED + " > ")]
    assert closed == [HIDDEN_BODY, HIDDEN_NAME]
    assert rules[HIDDEN_BODY] == {"display": "none"}
    assert _rail(0).split("</button>\n", 1)[1].startswith(
        RAIL_HEADING + f'<div id="{RAIL_BODY_ID}">\n'
    )
    assert _rail(0).endswith("</div>\n</div>\n")
    assert "!important" not in RAIL_STYLE


def test_phone_width_keeps_the_name_beside_the_toggle() -> None:
    narrow = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    assert "h1" not in narrow
    assert "h1" not in RAIL_NARROW
    assert "@media" not in RAIL_STYLE
    assert PAGE_STYLE.count(RULE) == 1
    assert PAGE_STYLE.index(RULE) < PAGE_STYLE.index(NARROW_OPEN)
