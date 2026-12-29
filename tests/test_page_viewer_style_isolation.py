"""The page's own style rules cannot match inside the API viewer's mount, #app, on any page variant."""

import pytest
from page_harness import page_tree

from portdeck.proxy import (
    PAGE,
    PAGE_STYLE,
    PANEL_LINES_STYLE,
    PRESS_PROBING_OFF_LINE,
    _inline_blocks,
    _page,
)

FIXED_TOKEN = "invented-page-token-" + "0" * 23
VIEWER_MOUNT = '<div id="app"></div>\n'
MOUNT_CALL = 'Scalar.createApiReference("#app", loaded)'
ANCHORS = (
    "#portdeck-catalog", "#portdeck-listing", "#portdeck-rail", ".portdeck-panel > section"
)
EXACT = (
    "#portdeck-shell",
    "#portdeck-shell > .portdeck-panel",
    "#portdeck-viewer-empty",
    "#portdeck-discovery-empty",
    "#portdeck-press-off",
    "#portdeck-viewer-heading",
    "#portdeck-discovery-heading",
    "#portdeck-discovery-intro",
    '#portdeck-shell:has(#portdeck-rail-toggle[aria-expanded="false"])',
    '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])',
    (
        '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])'
        ' > #portdeck-rail-body'
    ),
    '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"]) > h1',
)
LINE_IDS = ("portdeck-viewer-heading", "portdeck-discovery-heading", "portdeck-discovery-intro")
VARIANTS = [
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
]
LEAKS = (
    "body",
    "html",
    ":root",
    "*",
    "a",
    "table",
    "button",
    "code",
    "div",
    "section button",
    "body section",
    "body > div",
    "#app",
    "#app button",
    "body > section ~ div",
    "body > section + div",
    "#portdeck-catalog ~ div",
    "body > sectionx",
    ".portdeck-panel",
    ".portdeck-panel > div",
    ".portdeck-panel > section ~ div",
    ".portdeck-panel > section + div",
    ".portdeck-panel > sectionx",
    "#portdeck-shell button",
    "#portdeck-shell > .portdeck-panel button",
    "#portdeck-shell > .portdeck-panel > div",
    "#portdeck-rail-body",
    "#portdeck-shell:has(#app)",
    '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"]) ~ div',
    (
        '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])'
        ' > :not(#portdeck-rail-toggle)'
    ),
    '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"]) > h1 *',
    "h2",
    "h3",
    "p",
    ".portdeck-panel > h2",
    "#portdeck-panel-services > h2",
    "#portdeck-panel-discovery > div",
    "#portdeck-panel-services h2",
)


def _variant(options) -> str:
    return _page(FIXED_TOKEN, (), "127.0.0.1:9123", end_leftovers=False, **options)


def _selectors(css) -> list[str]:
    prelude = ""
    result = []
    index = 0
    while index < len(css):
        char = css[index]
        if char == "{":
            head = prelude.strip()
            if head.startswith("@"):
                assert head.split(" ", 1)[0] == "@media"
                prelude = ""
            else:
                result.extend(s.strip() for s in head.split(","))
                closed = css.index("}", index)
                assert "{" not in css[index + 1 : closed]
                index = closed
                prelude = ""
        elif char == "}":
            prelude = ""
        else:
            prelude += char
        index += 1
    assert prelude.strip() == ""
    return result


def _outside_viewer(selector) -> bool:
    return (
        "+" not in selector
        and "~" not in selector
        and (
            selector in EXACT
            or any(selector == a or selector.startswith(a + " ") for a in ANCHORS)
        )
    )


EXACT_ONLY = (
    "#portdeck-shell > footer",
    "#portdeck-shell > footer *",
    "#portdeck-viewer-empty ~ *",
    "#portdeck-viewer-empty *",
    "#portdeck-shell footer",
    "#portdeck-discovery-empty *",
    "#portdeck-press-off *",
    "#portdeck-press-off ~ *",
    "#portdeck-viewer-heading ~ *",
    "#portdeck-viewer-heading *",
    "#portdeck-viewer-heading + div",
    "#portdeck-discovery-heading *",
    "#portdeck-discovery-intro *",
    "#portdeck-discovery-intro ~ *",
)


def test_parser_reads_media_nested_rules():
    assert _selectors("@media (x) {\n  a, b { c: d; }\n}\ne { f: g; }\n") == ["a", "b", "e"]


@pytest.mark.parametrize("selector", LEAKS)
def test_checker_refuses_a_selector_that_could_reach_the_viewer(selector):
    assert not _outside_viewer(selector)


def test_checker_accepts_every_rule_of_the_page_style():
    sels = _selectors(_inline_blocks(PAGE_STYLE, "style")[0])
    assert sels
    assert all(_outside_viewer(s) for s in sels)


@pytest.mark.parametrize("options", VARIANTS)
def test_no_page_style_rule_can_match_inside_the_viewer(options):
    page = _variant(options)
    blocks = _inline_blocks(page, "style")
    assert blocks
    for block in blocks:
        for selector in _selectors(block):
            assert _outside_viewer(selector), selector
    assert 'rel="stylesheet"' not in page


@pytest.mark.parametrize("options", VARIANTS)
def test_viewer_mount_is_a_div_outside_every_section(options):
    page = _variant(options)
    assert page.count(VIEWER_MOUNT) == 1
    assert page.count('id="app"') == 1
    before = page.split(VIEWER_MOUNT, 1)[0]
    assert before.count("<section") == before.count("</section>")
    assert page.count('<section id="portdeck-catalog">') == 1
    assert PAGE.count(MOUNT_CALL) == 1


@pytest.mark.parametrize("selector", EXACT_ONLY)
def test_exact_text_selectors_admit_no_descendant_or_sibling(selector):
    assert not _outside_viewer(selector)


def _walk(node, path):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child, path
            yield from _walk(child, path + [child])


@pytest.mark.parametrize("options", VARIANTS)
def test_exact_text_rules_match_nothing_in_or_around_the_viewer(options):
    tree = page_tree(_variant(options))
    elements = list(_walk(tree, [tree]))
    apps = [(e, path) for e, path in elements if e["attrs"].get("id") == "app"]
    assert len(apps) == 1
    app, app_path = apps[0]
    ids = [e["attrs"].get("id") for e, _ in elements]
    assert ids.count("portdeck-viewer-empty") == 1
    footers = [(e, path) for e, path in elements if e["tag"] == "footer"]
    assert len(footers) == 1
    assert footers[0][1][-1]["attrs"].get("id") == "portdeck-rail-body"
    expected = 1 if "listing" not in options and "add" not in options else 0
    assert ids.count("portdeck-discovery-empty") == expected
    press_off = 1 if "listing" in options and not options.get("probe") else 0
    assert ids.count("portdeck-press-off") == press_off
    for line_id in LINE_IDS:
        assert ids.count(line_id) == 1
    matched = [
        e for e, path in elements
        if e["attrs"].get("id") in (
            "portdeck-viewer-empty", "portdeck-discovery-empty", "portdeck-press-off", *LINE_IDS
        )
        or (e["tag"] == "footer" and path[-1]["attrs"].get("id") == "portdeck-rail-body")
    ]
    assert matched
    for element in matched:
        assert element is not app
        assert not any(element is ancestor for ancestor in app_path)
    for element, _ in _walk(app, [app]):
        assert element["tag"] != "footer"
        assert element["attrs"].get("id") not in (
            "portdeck-viewer-empty", "portdeck-discovery-empty", "portdeck-press-off", *LINE_IDS
        )


def test_panel_lines_rules_are_the_three_exact_ids():
    selectors = _selectors(PANEL_LINES_STYLE)
    assert selectors == ["#" + line_id for line_id in LINE_IDS]
    assert all(_outside_viewer(s) for s in selectors)


def test_some_variant_shows_the_probing_off_line():
    assert any(PRESS_PROBING_OFF_LINE in _variant(o) for o in VARIANTS)
    assert 'id="portdeck-press-off"' in PRESS_PROBING_OFF_LINE
