"""The page's own section padding and form-control spacing, read from the served style."""

from pathlib import Path

from starlette.testclient import TestClient

from portdeck.proxy import (
    NARROW_OPEN,
    PAGE_SPACING,
    PAGE_STYLE,
    _inline_blocks,
    build_app,
)
from portdeck.settings import Settings

OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
CONTROLS = (
    ".portdeck-panel > section input",
    ".portdeck-panel > section select",
    ".portdeck-panel > section textarea",
    ".portdeck-panel > section button",
)
COLOURS = {"color", "background-color", "border-color"}


def _rules(block: str) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for line in block.splitlines():
        if not line.strip():
            continue
        selectors, declared = line.strip().split(" { ", 1)
        declarations = declared.removesuffix(" }").removesuffix(";")
        pairs = dict(part.split(": ", 1) for part in declarations.split("; "))
        for selector in selectors.split(", "):
            rules[selector] = pairs
    return rules


def test_spacing_is_one_unscoped_segment_between_the_schemes_and_the_narrow_rule():
    assert PAGE_STYLE.count(PAGE_SPACING) == 1
    at = PAGE_STYLE.index(PAGE_SPACING)
    assert PAGE_STYLE.index(DARK_OPEN) < at < PAGE_STYLE.index(NARROW_OPEN)
    assert "@media" not in PAGE_SPACING


def test_sections_are_padded():
    assert _rules(PAGE_SPACING)[".portdeck-panel > section"]["padding"] == "1em"


def test_form_controls_set_padding_font_border_and_spacing():
    rules = _rules(PAGE_SPACING)
    for selector in CONTROLS:
        declared = rules[selector]
        assert declared["font"] == "inherit"
        assert {"padding", "border-width", "border-style", "margin"} <= set(declared)
        assert declared["border-style"] == "solid"
        assert not ({"border"} | COLOURS) & set(declared)


def test_labels_are_spaced():
    assert "margin-right" in _rules(PAGE_SPACING)[".portdeck-panel > section label"]


def test_spacing_reaches_only_portdecks_sections():
    for selector in _rules(PAGE_SPACING):
        assert selector.startswith(".portdeck-panel > section")
    for fragment in ("#app", "scalar", "portdeck-add", "portdeck-listing"):
        assert fragment not in PAGE_SPACING.lower()


def test_both_schemes_still_colour_every_control():
    for opening in (LIGHT_OPEN, DARK_OPEN):
        rules = _rules(PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0])
        for selector in CONTROLS:
            assert set(rules[selector]) >= COLOURS


def test_nothing_is_fetched_for_spacing():
    for fragment in ("url(", "@import", "@font-face", "http", "//"):
        assert fragment not in PAGE_SPACING


def test_served_page_carries_the_spacing_permitted_by_policy():
    client = TestClient(
        build_app((), OFF), base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
    )
    response = client.get("/")
    styles = _inline_blocks(response.text, "style")
    assert len(styles) == 1
    assert PAGE_SPACING in styles[0]
    directives = dict(
        d.split(" ", 1) for d in response.headers["content-security-policy"].split("; ")
    )
    assert directives["style-src"] == "'self' 'unsafe-inline'"
