"""Disabled buttons look disabled in both colour schemes and do not light up on hover."""

import pytest

from portdeck.proxy import (
    CONTROL_STYLE,
    DISABLED_STYLE,
    NARROW_OPEN,
    PAGE_STYLE,
    _inline_blocks,
    _page,
)

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
S = ".portdeck-panel > section"
TARGETS = ("button", "#portdeck-batch-press")
LOOK = {
    "color": "var(--portdeck-muted)",
    "background-color": "var(--portdeck-bg)",
    "border-color": "var(--portdeck-border)",
    "opacity": "0.6",
    "cursor": "not-allowed",
}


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


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    return PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]


def test_disabled_style_is_served_once_after_the_schemes_and_controls() -> None:
    assert PAGE_STYLE.count(DISABLED_STYLE) == 1
    assert (
        PAGE_STYLE.index(DARK_OPEN)
        < PAGE_STYLE.index(CONTROL_STYLE)
        < PAGE_STYLE.index(DISABLED_STYLE)
        < PAGE_STYLE.index(NARROW_OPEN)
    )
    assert "@media" not in DISABLED_STYLE
    assert "!important" not in DISABLED_STYLE


def test_every_disabled_selector_has_the_muted_look() -> None:
    rules = _rules(DISABLED_STYLE)
    assert set(rules) == {
        f"{S} {t}:disabled{s}" for t in TARGETS for s in ("", ":hover", ":active")
    }
    for declarations in rules.values():
        assert declarations == LOOK


def test_hover_and_active_are_cancelled() -> None:
    rules = _rules(DISABLED_STYLE)
    for t in TARGETS:
        assert f"{S} {t}:disabled:hover" in rules
        assert f"{S} {t}:disabled:active" in rules
    for scheme in ("light", "dark"):
        assert f"{S} button:hover" in _rules(_scheme(scheme))
    assert f"{S} #portdeck-batch-press:hover" in _rules(CONTROL_STYLE)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_each_scheme_gives_the_rule_its_own_values(scheme: str) -> None:
    shell = _rules(_scheme(scheme))["#portdeck-shell"]
    names = [part.split(")", 1)[0] for part in DISABLED_STYLE.split("var(")[1:]]
    assert names
    for name in names:
        assert name in shell
    for value in LOOK.values():
        assert "#" not in value
    light = _rules(_scheme("light"))["#portdeck-shell"]
    dark = _rules(_scheme("dark"))["#portdeck-shell"]
    for name in ("--portdeck-muted", "--portdeck-bg"):
        assert light[name] != dark[name]


def test_served_page_carries_the_rule_and_uses_the_disabled_attribute() -> None:
    page = _page(
        "invented-page-token-" + "0" * 23,
        (),
        "127.0.0.1:9123",
        end_leftovers=False,
        live={},
        listing=("invented-ctx-east",),
        add=True,
        probe=True,
    )
    assert DISABLED_STYLE in _inline_blocks(page, "style")[0]
    assert " disabled>" in page
    assert "aria-disabled" not in page
