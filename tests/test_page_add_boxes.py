"""The batch add summary and the by-hand add form each sit in one bordered rounded box."""

import pytest
from page_harness import page_tree

from portdeck.proxy import (
    ADD_BOX_STYLE,
    ADD_FOLD,
    ADD_SECTION,
    ADD_SECTION_OPEN,
    ADD_SUMMARY,
    BATCH_SUMMARY_ID,
    NARROW_OPEN,
    PAGE_STYLE,
    _page,
)

FIXED_TOKEN = "invented-page-token-" + "0" * 23
SECTION = ".portdeck-panel > section"
BOXES = (SECTION + " #" + BATCH_SUMMARY_ID, SECTION + " details")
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


def _children(node):
    return [child for child in node["children"] if isinstance(child, dict)]


def _elements(node):
    for child in _children(node):
        yield child
        yield from _elements(child)


def _text(node):
    return "".join(
        child if isinstance(child, str) else _text(child) for child in node["children"]
    )


def _by_id(tree, wanted):
    found = [node for node in _elements(tree) if node["attrs"].get("id") == wanted]
    assert len(found) == 1
    return found[0]


def _variant(**options) -> str:
    return _page(FIXED_TOKEN, (), "127.0.0.1:9123", end_leftovers=False, live={}, **options)


def test_the_box_style_is_served_once_before_the_narrow_rule():
    assert PAGE_STYLE.count(ADD_BOX_STYLE) == 1
    assert (
        PAGE_STYLE.index(DARK_OPEN)
        < PAGE_STYLE.index(ADD_BOX_STYLE)
        < PAGE_STYLE.index(NARROW_OPEN)
    )


def test_both_boxes_have_one_border_a_rounded_radius_and_padding():
    for selector in BOXES:
        rule = _rules(ADD_BOX_STYLE)[selector]
        assert rule["border-width"] == "1px"
        assert rule["border-style"] == "solid"
        assert 6 <= int(rule["border-radius"].removesuffix("px")) <= 10
        assert "padding" in rule
        assert "border" not in rule


def test_both_boxes_take_their_colours_from_the_palette():
    for selector in BOXES:
        rule = _rules(ADD_BOX_STYLE)[selector]
        assert rule["border-color"] == "var(--portdeck-border)"
        assert rule["background-color"] == "var(--portdeck-surface)"
    for opening in (LIGHT_OPEN, DARK_OPEN):
        block = PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]
        assert "--portdeck-border:" in block
        assert "--portdeck-surface:" in block


def test_the_empty_summary_box_drops_its_border_and_padding_but_stays_shown():
    empty = SECTION + " #" + BATCH_SUMMARY_ID + ":has(> p:empty):has(> ul:empty)"
    assert _rules(ADD_BOX_STYLE)[empty] == {"padding": "0", "margin": "0", "border-width": "0"}
    assert "display" not in ADD_BOX_STYLE


def test_the_batch_answer_and_results_sit_in_one_box():
    tree = page_tree(_variant(listing=("invented-ctx-east",), add=True, probe=True))
    box = _by_id(tree, BATCH_SUMMARY_ID)
    assert box["tag"] == "div"
    inside = _children(box)
    assert [node["attrs"].get("id") for node in inside] == [
        "portdeck-batch-answer",
        "portdeck-batch-results",
    ]
    assert [node["tag"] for node in inside] == ["p", "ul"]
    assert inside[0]["attrs"].get("role") == "status"
    assert inside[0]["attrs"].get("aria-live") == "polite"
    section = _by_id(tree, "portdeck-batch")
    assert section["tag"] == "section"
    assert any(node is box for node in _elements(section))


@pytest.mark.parametrize(
    ("listing", "opened"),
    [(("invented-ctx-east",), False), ((), True)],
)
def test_the_hand_form_is_collapsible(listing, opened):
    tree = page_tree(_variant(listing=listing, add=True))
    section = _by_id(tree, "portdeck-add")
    details = _children(section)[1]
    assert details["tag"] == "details"
    summary = _children(details)[0]
    assert summary["tag"] == "summary"
    assert _text(summary) == ADD_SUMMARY
    fields = [node for node in _elements(section) if "data-field" in node["attrs"]]
    assert fields
    folded = list(_elements(details))
    assert all(any(node is field for node in folded) for field in fields)
    assert ("open" in details["attrs"]) == opened


def test_the_fold_markup_is_unchanged():
    assert ADD_FOLD == "<details>\n"
    assert ADD_SECTION.count("<details") == ADD_SECTION_OPEN.count("<details") == 1
