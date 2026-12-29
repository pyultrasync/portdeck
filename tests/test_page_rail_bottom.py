"""The rail's last line sits at the bottom of the full-height rail at desktop width, per the
approved mockup."""

from pathlib import Path

from page_harness import SERVICES, page_tree, served_page

from portdeck.proxy import (
    FOOTER_ELEMENT,
    NARROW_OPEN,
    PAGE_STYLE,
    RAIL_BODY_ID,
    RAIL_CLOSED,
    RAIL_NARROW,
    RAIL_STYLE,
    RAIL_WIDE,
    WIDE_OPEN,
    _rail,
    build_app,
)
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
BODY = "#portdeck-rail > #portdeck-rail-body"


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


def _find(node: dict, element_id: str) -> dict | None:
    if node["attrs"].get("id") == element_id:
        return node
    for child in node["children"]:
        if isinstance(child, dict):
            found = _find(child, element_id)
            if found is not None:
                return found
    return None


def _last_element(node: dict) -> dict:
    return [child for child in node["children"] if isinstance(child, dict)][-1]


def test_wide_block_is_the_exact_complement_of_phone_width() -> None:
    assert WIDE_OPEN == "@media not all and (max-width: 600px) {\n"
    assert PAGE_STYLE.count(WIDE_OPEN) == 1
    assert PAGE_STYLE.count(RAIL_STYLE + WIDE_OPEN + RAIL_WIDE + "}\n" + NARROW_OPEN) == 1


def test_rail_is_a_two_row_grid() -> None:
    assert _rules(RAIL_WIDE)["#portdeck-rail"] == {
        "display": "grid",
        "grid-template-columns": "auto 1fr",
        "grid-template-rows": "auto 1fr",
        "align-items": "center",
    }


def test_rail_body_fills_the_rest_as_a_column() -> None:
    assert RAIL_BODY_ID == "portdeck-rail-body"
    assert _rules(RAIL_WIDE)[BODY] == {
        "grid-column": "1 / -1",
        "align-self": "stretch",
        "display": "flex",
        "flex-direction": "column",
        "gap": "1em",
    }


def test_last_line_is_pushed_to_the_end() -> None:
    assert _rules(RAIL_WIDE)["#portdeck-rail footer"] == {"margin-top": "auto"}
    assert _rules(RAIL_STYLE)["#portdeck-rail footer"]["margin-top"] == "1em"
    assert set(_rules(RAIL_WIDE)) == {"#portdeck-rail", BODY, "#portdeck-rail footer"}


def test_hidden_rail_still_shows_only_the_toggle() -> None:
    closed = RAIL_CLOSED + " > #" + RAIL_BODY_ID
    assert _rules(RAIL_STYLE)[closed] == {"display": "none"}
    for word in ("!important", "aria-expanded", "hidden", "h1", "var(", "@media"):
        assert word not in RAIL_WIDE


def test_last_line_is_the_last_element_inside_the_hidden_part() -> None:
    assert _rail(0).endswith(FOOTER_ELEMENT + "</div>\n</div>\n")
    tree = page_tree(served_page(build_app(SERVICES, SETTINGS)).text)
    rail = _find(tree, "portdeck-rail")
    assert rail is not None
    body = _last_element(rail)
    assert body["attrs"]["id"] == RAIL_BODY_ID
    assert _last_element(body)["tag"] == "footer"


def test_phone_width_rules_are_untouched() -> None:
    narrow = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    assert RAIL_NARROW in narrow
    for word in ("grid", "margin-top", RAIL_BODY_ID):
        assert word not in narrow
    assert RAIL_WIDE not in narrow
    assert PAGE_STYLE.index(WIDE_OPEN) < PAGE_STYLE.index(NARROW_OPEN)
