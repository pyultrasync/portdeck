"""The selected rail tab's accent fill and the services count pill."""

from pathlib import Path

from page_harness import SERVICES, page_tree, served_page

from portdeck.proxy import PAGE_STYLE, RAIL_STYLE, TAB_COUNT_CLASS, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
FILLS = {"light": "#e3eef7", "dark": "#1f3445"}
SELECTED = '#portdeck-rail button[aria-selected="true"]'
PILL = "#portdeck-rail ." + TAB_COUNT_CLASS
SERVICES_TAB = "portdeck-tab-services"
BRACKETS = "()[]{}<>"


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


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _services_tab(services):
    tree = page_tree(served_page(build_app(services, SETTINGS)).text)
    tabs = [e for e in _elements(tree) if e["attrs"].get("id") == SERVICES_TAB]
    assert len(tabs) == 1
    return tabs[0]


def test_selected_tab_is_filled_with_the_accent_in_each_scheme():
    rule = _rules(RAIL_STYLE)[SELECTED]
    assert rule["background-color"] == "var(--portdeck-accent-fill)"
    assert rule["font-weight"] == "bold"
    for scheme, fill in FILLS.items():
        assert _rules(_scheme(scheme))["#portdeck-shell"]["--portdeck-accent-fill"] == fill


def test_selected_fill_comes_after_both_schemes():
    assert PAGE_STYLE.count(RAIL_STYLE) == 1
    assert PAGE_STYLE.index(RAIL_STYLE) > PAGE_STYLE.index(DARK_OPEN) > PAGE_STYLE.index(LIGHT_OPEN)


def test_count_pill_is_rounded():
    rule = _rules(RAIL_STYLE)[PILL]
    assert rule["border-radius"].endswith("px")
    assert int(rule["border-radius"].removesuffix("px")) > 0
    assert rule["display"] == "inline-block"


def test_count_renders_in_its_own_pill_without_brackets():
    tab = _services_tab(SERVICES)
    pills = [e for e in _elements(tab) if e["attrs"].get("class") == TAB_COUNT_CLASS]
    assert len(pills) == 1
    assert pills[0]["tag"] == "span"
    assert _text(pills[0]) == "2"
    for ch in BRACKETS:
        assert ch not in _text(tab)


def test_tab_name_separates_label_and_count():
    for services, count in ((SERVICES, 2), ((), 0)):
        tab = _services_tab(services)
        assert _text(tab) == f"portdeck services {count}"
        assert f"services{count}" not in _text(tab)
        assert "aria-selected" in tab["attrs"]


def test_pill_is_only_in_the_rail():
    text = served_page(build_app(SERVICES, SETTINGS)).text
    assert text.count(f'class="{TAB_COUNT_CLASS}"') == 1
