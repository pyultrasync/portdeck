"""The look of the page's controls: hover tint, compact row buttons, labels, one primary button."""

from portdeck.proxy import (
    BATCH_PRESS_ID,
    BATCH_SECTION,
    CONTROL_STYLE,
    FORWARD_DOT_STYLE,
    NARROW_OPEN,
    PAGE_STYLE,
    START_ALL_ELEMENT,
    START_ALL_HOOK,
    _inline_blocks,
    _page,
)

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
S = ".portdeck-panel > section"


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


def test_control_style_is_served_once_outside_the_schemes() -> None:
    assert PAGE_STYLE.count(CONTROL_STYLE) == 1
    assert (
        PAGE_STYLE.index(FORWARD_DOT_STYLE)
        < PAGE_STYLE.index(CONTROL_STYLE)
        < PAGE_STYLE.index(NARROW_OPEN)
    )
    assert "@media" not in CONTROL_STYLE


def test_only_palette_variables() -> None:
    for declarations in _rules(CONTROL_STYLE).values():
        for value in declarations.values():
            assert "#" not in value
    light = PAGE_STYLE.split(LIGHT_OPEN, 1)[1].split("\n}\n", 1)[0]
    names = [part.split(")", 1)[0] for part in CONTROL_STYLE.split("var(--portdeck-")[1:]]
    assert names
    for name in names:
        assert f"--portdeck-{name}:" in light


def test_inputs_tint_on_hover() -> None:
    rules = _rules(CONTROL_STYLE)
    for tag in ("input", "select", "textarea"):
        assert rules[f"{S} {tag}:hover"] == {"border-color": "var(--portdeck-accent)"}


def test_row_buttons_are_compact() -> None:
    assert _rules(CONTROL_STYLE)[f"{S} td button"] == {
        "padding": "0.125em 0.5em",
        "font-size": "0.875em",
        "margin": "0",
    }


def test_field_labels_sit_above_in_small_muted_text() -> None:
    rules = _rules(CONTROL_STYLE)
    assert rules[f"{S} label"] == {
        "display": "block",
        "font-size": "0.85em",
        "color": "var(--portdeck-muted)",
    }
    for tag in ("input", "select", "textarea"):
        assert rules[f"{S} label > {tag}"] == {
            "display": "block",
            "font-size": "calc(1em / 0.85)",
        }


def test_add_selected_is_the_one_primary_button() -> None:
    rules = _rules(CONTROL_STYLE)
    selector = f"{S} #{BATCH_PRESS_ID}"
    assert rules[selector] == {
        "background-color": "var(--portdeck-accent)",
        "border-color": "var(--portdeck-accent)",
        "color": "var(--portdeck-surface)",
        "font-weight": "600",
    }
    assert rules[selector + ":hover"] == {
        "background-color": "var(--portdeck-accent-fill)",
        "color": "var(--portdeck-accent)",
    }
    assert PAGE_STYLE.count("background-color: var(--portdeck-accent);") == 1


def test_start_all_stays_plain() -> None:
    assert START_ALL_HOOK not in CONTROL_STYLE
    assert START_ALL_HOOK not in PAGE_STYLE
    assert "class=" not in START_ALL_ELEMENT


def test_served_page_has_one_add_selected_button() -> None:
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
    assert page.count(f'id="{BATCH_PRESS_ID}"') == 1
    assert BATCH_SECTION in page
    assert CONTROL_STYLE in _inline_blocks(page, "style")[0]
