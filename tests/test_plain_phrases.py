"""Every forward state and probe result reads as a plain phrase, with the raw word on hover, on
first paint and after each read; kubectl is reached only through the one fake in
tests/conftest.py."""

import json

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    FORWARD_PHRASES,
    PROBE_FORWARD_FAILED,
    PROBE_PHRASES,
    PROBE_STATES,
    STATUS_NOT_STARTED,
    build_app,
)
from portdeck.settings import Settings

CELL = (
    'const cell = () => catalogCell($$("#portdeck-catalog tbody tr")[0], "forward");\n'
    'const read = () => [partText(0, "forward", "state"), cell().getAttribute("title")];\n'
)


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _catalog_rows(app) -> list[dict]:
    tree = page_tree(served_page(app).text)
    catalog = next(e for e in _elements(tree) if e["attrs"].get("id") == "portdeck-catalog")
    tbody = next(e for e in _elements(catalog) if e["tag"] == "tbody")
    return [e for e in _elements(tbody) if e["tag"] == "tr"]


def _forward_cell(row: dict) -> dict:
    return next(
        c
        for c in row["children"]
        if isinstance(c, dict) and c["tag"] == "td" and c["attrs"].get("data-col") == "forward"
    )


def _state(cell: dict) -> dict:
    return next(
        c
        for c in cell["children"]
        if isinstance(c, dict) and c["attrs"].get("data-part") == "state"
    )


def _controlled(tmp_path, snapshot):
    return build_app(
        SERVICES,
        Settings(port=9123, registry_path=tmp_path / "services.toml"),
        live=lambda: snapshot,
        page_forward=(lambda s: None, lambda s: None),
    )


def _plain(table: dict):
    for key, phrase in table.items():
        assert isinstance(phrase, str) and phrase, key
        assert phrase != key


def test_every_forward_state_has_a_phrase():
    """Fails when a forward state has no phrase, or a phrase is empty or the raw word."""
    assert set(FORWARD_PHRASES) == set(forward.LIVE_STATES) | {STATUS_NOT_STARTED}
    _plain(FORWARD_PHRASES)


def test_every_probe_result_has_a_phrase():
    """Fails when a probe result has no phrase, or a phrase is empty or the raw word."""
    assert set(PROBE_PHRASES) == set(PROBE_STATES) | {PROBE_FORWARD_FAILED}
    _plain(PROBE_PHRASES)


@pytest.mark.parametrize("state", forward.LIVE_STATES)
def test_first_paint_shows_the_phrase_with_the_raw_word_on_hover(tmp_path, kubectl, state):
    """Fails when the first paint shows the raw word or drops it from the hover title."""
    rows = _catalog_rows(_controlled(tmp_path, {"demo-orders": LiveState(state, "x")}))
    first, second = _forward_cell(rows[0]), _forward_cell(rows[1])
    assert _text(_state(first)) == FORWARD_PHRASES[state]
    assert first["attrs"]["title"] == state
    assert _text(_state(second)) == CATALOG_BLANK
    assert "title" not in second["attrs"]
    assert kubectl.calls == []


def test_first_paint_without_controls_is_unchanged(tmp_path, kubectl):
    """Fails when a page without forward controls gains a phrase or a hover title."""
    app = build_app(SERVICES, Settings(port=9123, registry_path=tmp_path / "services.toml"))
    rows = _catalog_rows(app)
    assert rows
    for row in rows:
        cell = _forward_cell(row)
        assert _text(_state(cell)) == CATALOG_BLANK
        assert "title" not in cell["attrs"]
    assert kubectl.calls == []


def test_both_scripts_carry_the_one_table(tmp_path, kubectl):
    """Fails when a page script carries a phrase table other than the Python one."""
    forward_page = served_page(_controlled(tmp_path, {})).text
    assert "const FORWARD_PHRASES = " + json.dumps(FORWARD_PHRASES) + ";\n" in forward_page
    assert kubectl.calls == []


@pytest.mark.parametrize("state", forward.LIVE_STATES)
def test_first_status_read_keeps_the_phrase(tmp_path, kubectl, state):
    """Fails when the first /status read replaces the phrase with the raw word."""
    app = _controlled(tmp_path, {"demo-orders": LiveState(state, "x")})
    routes = {"GET /status": [[200, [{"name": "demo-orders", "state": state, "reason": "x"}]]]}
    steps = CELL + f"await settle();\nawait tick({CATALOG_EVERY_MS});\nemit(read());\n"
    out = run_page(app, routes, steps)
    assert out["result"] == [FORWARD_PHRASES[state], state]
    assert kubectl.calls == []


def test_status_reads_move_through_every_state(tmp_path, kubectl):
    """Fails when a /status read leaves a stale phrase or title, or hides an unknown word."""
    states = list(FORWARD_PHRASES) + ["invented-state"]
    steps = (
        CELL
        + "const seen = [];\n"
        + f"for (const s of {json.dumps(states)}) {{\n"
        + "  route('GET /status', [[200, [{name: \"demo-orders\", state: s, reason: \"x\"}]]]);\n"
        + f"  await tick({CATALOG_EVERY_MS});\n"
        + "  seen.push(read());\n"
        + "}\n"
        + "emit(seen);\n"
    )
    out = run_page(_controlled(tmp_path, {}), {}, steps)
    assert out["result"] == [[FORWARD_PHRASES.get(s, s), s] for s in states]
    assert kubectl.calls == []
