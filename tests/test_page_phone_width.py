"""The page's viewport meta and the services table's phone-width rules, read as text."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    NARROW_OPEN,
    PAGE_STYLE,
    PAGE_VIEWPORT,
    _inline_blocks,
    _page,
    build_app,
)
from portdeck.settings import Settings

OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
FIXED_TOKEN = "invented-page-token-" + "0" * 23
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
RAIL_CLOSED_AT = '#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])'
SHELL_CLOSED_AT = '#portdeck-shell:has(#portdeck-rail-toggle[aria-expanded="false"])'
NARROW_LAYOUT = ("#portdeck-shell", SHELL_CLOSED_AT, "#portdeck-rail", RAIL_CLOSED_AT)


def _get():
    client = TestClient(
        build_app((), OFF), base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
    )
    return client.get("/")


def test_served_page_declares_device_width_viewport():
    text = _get().text
    assert text.count(PAGE_VIEWPORT) == 1
    assert "width=device-width" in PAGE_VIEWPORT
    assert "initial-scale=1" in PAGE_VIEWPORT
    assert text.count('name="viewport"') == 1
    charset = text.index('<meta charset="utf-8">')
    assert charset < text.index(PAGE_VIEWPORT) < text.index("<title>portdeck</title>")


@pytest.mark.parametrize(
    "options",
    [
        {"live": None, "listing": ()},
        {"live": {}, "listing": ()},
        {"live": {}, "listing": ("invented-ctx-east",), "add": True, "probe": True},
    ],
)
def test_every_page_variant_keeps_one_viewport(options):
    page = _page(FIXED_TOKEN, (), "127.0.0.1:9123", end_leftovers=False, **options)
    assert page.count(PAGE_VIEWPORT) == 1


def test_narrow_rule_is_one_phone_width_block_after_the_schemes():
    assert NARROW_OPEN == "@media (max-width: 600px) {\n"
    assert PAGE_STYLE.count(NARROW_OPEN) == 1
    assert PAGE_STYLE.index(DARK_OPEN) < PAGE_STYLE.index(NARROW_OPEN)
    assert PAGE_STYLE.endswith("}\n</style>\n")


def test_narrow_rules_reach_only_the_two_tables_and_the_rail():
    block = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    rules = []
    for line in block.splitlines():
        if line.strip():
            selectors, declarations = line.strip().split(" { ", 1)
            rules.append((selectors.split(", "), declarations))
    assert rules
    for selectors, _ in rules:
        for selector in selectors:
            assert selector in NARROW_LAYOUT or selector.startswith(
                ("#portdeck-catalog ", "#portdeck-listing ", "#portdeck-rail ")
            )
    assert set(NARROW_LAYOUT) | {
        '#portdeck-rail [role="tablist"]',
        '#portdeck-rail [role="tab"]',
        '#portdeck-rail button[aria-selected="true"]',
    } <= {s for selectors, _ in rules for s in selectors}
    (stacked,) = [
        selectors
        for selectors, declared in rules
        if "display: block" in declared and selectors[0].startswith("#portdeck-catalog ")
    ]
    assert stacked.count("#portdeck-catalog tr:not([hidden])") == 1
    assert "#portdeck-catalog tr" not in stacked
    assert "#portdeck-catalog td" in stacked
    assert any(
        "#portdeck-catalog button" in selectors and "max-width: 100%" in declared
        for selectors, declared in rules
    )
    assert "display: none" not in block


def test_narrow_rail_is_a_top_bar():
    block = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    d = {}
    for line in block.splitlines():
        if line.strip():
            selectors, declarations = line.strip().split(" { ", 1)
            declarations = declarations.removesuffix(" }").removesuffix(";")
            pairs = dict(pair.split(": ", 1) for pair in declarations.split("; "))
            for selector in selectors.split(", "):
                d[selector] = pairs
    assert d["#portdeck-rail"] == {
        "position": "static",
        "width": "100%",
        "height": "auto",
        "overflow-y": "visible",
        "border-width": "0 0 1px 0",
    }
    assert d[RAIL_CLOSED_AT] == {"width": "100%"}
    assert d["#portdeck-shell"] == d[SHELL_CLOSED_AT] == {"padding": "1em"}
    tablist = d['#portdeck-rail [role="tablist"]']
    assert tablist["display"] == "flex"
    assert tablist["flex-direction"] == "row"
    assert d['#portdeck-rail [role="tab"]']["border-width"] == "0 0 3px 0"
    assert d['#portdeck-rail button[aria-selected="true"]'] == {
        "border-bottom-color": "var(--portdeck-accent)"
    }


def test_narrow_rule_keeps_the_header_cells():
    text = _get().text
    assert "<thead>" in text
    head = text.split('<section id="portdeck-catalog">', 1)[1].split("</thead>", 1)[0]
    assert head.count('<th scope="col">') == 5


def test_served_style_with_the_narrow_rule_is_permitted_by_policy():
    response = _get()
    styles = _inline_blocks(response.text, "style")
    assert len(styles) == 1
    assert NARROW_OPEN in styles[0]
    directives = dict(
        d.split(" ", 1) for d in response.headers["content-security-policy"].split("; ")
    )
    assert directives["style-src"] == "'self' 'unsafe-inline'"
