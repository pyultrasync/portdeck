"""The round dot before each forward state word: CSS-only, scoped, coloured per scheme; kubectl is
reached only through the one fake in tests/conftest.py."""

from pathlib import Path

import pytest
from page_harness import SERVICES, served_page

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    FORWARD_DOT_STYLE,
    FORWARD_HOOK_OFF,
    FORWARD_HOOK_ON,
    FORWARD_MARK_OFF,
    FORWARD_MARK_ON,
    NARROW_OPEN,
    PAGE_SPACING,
    PAGE_STYLE,
    build_app,
)
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
DOTS = {
    "light": {FORWARD_HOOK_ON: "#1a7f37", FORWARD_HOOK_OFF: "#8a939c"},
    "dark": {FORWARD_HOOK_ON: "#3fb950", FORWARD_HOOK_OFF: "#7d8590"},
}
WORDS = {
    "light": {FORWARD_HOOK_ON: "#1a7f37", FORWARD_HOOK_OFF: "#9a3412"},
    "dark": {FORWARD_HOOK_ON: "#3fb950", FORWARD_HOOK_OFF: "#fb923c"},
}
DOT_SELECTOR = ".portdeck-panel > section [data-forward-state]::before"


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    return PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]


def _rules(text: str) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("@", "}")):
            continue
        selector, declarations = line.split(" { ", 1)
        declarations = declarations.removesuffix(" }").removesuffix(";")
        rules[selector] = dict(pair.split(": ", 1) for pair in declarations.split("; "))
    return rules


def test_the_dot_rule_is_round_empty_and_scoped():
    assert FORWARD_DOT_STYLE.count("\n") == 1
    assert _rules(FORWARD_DOT_STYLE) == {
        DOT_SELECTOR: {
            "content": '""',
            "display": "inline-block",
            "width": "0.6em",
            "height": "0.6em",
            "border-radius": "50%",
            "margin-right": "0.35em",
            "vertical-align": "middle",
            "background-color": "var(--portdeck-dot)",
        }
    }


def test_the_dot_rule_sits_once_outside_the_scheme_blocks():
    assert PAGE_STYLE.count(FORWARD_DOT_STYLE) == 1
    at = PAGE_STYLE.index(FORWARD_DOT_STYLE)
    assert PAGE_STYLE.index(PAGE_SPACING) < at < PAGE_STYLE.index(NARROW_OPEN)
    for fragment in ("url(", "@import", "@font-face", "http", "//", "aria"):
        assert fragment not in FORWARD_DOT_STYLE


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_each_scheme_pins_the_dot_and_keeps_the_word_colour(scheme):
    rules = _rules(_scheme(scheme))
    for hook in (FORWARD_HOOK_ON, FORWARD_HOOK_OFF):
        selector = f'.portdeck-panel > section [data-forward-state="{hook}"]'
        assert rules[selector] == {
            "color": WORDS[scheme][hook],
            "--portdeck-dot": DOTS[scheme][hook],
        }
    assert DOT_SELECTOR not in rules


def test_every_marker_carries_the_dot_before_its_unchanged_word(kubectl):
    app = build_app(
        SERVICES,
        ON,
        live=lambda: {"demo-orders": LiveState("running", forward.REASON_FORWARDING)},
        page_forward=([].append, [].append),
    )
    text = served_page(app).text
    assert PAGE_STYLE in text
    tbody = text.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    for hook, word in (
        (FORWARD_HOOK_ON, FORWARD_MARK_ON),
        (FORWARD_HOOK_OFF, FORWARD_MARK_OFF),
    ):
        assert tbody.count(f'<span data-forward-state="{hook}">{word}</span>') == 1
    assert tbody.count("<span data-forward-state=") == len(SERVICES) == 2
    assert "aria-hidden" not in tbody
    assert kubectl.calls == []
