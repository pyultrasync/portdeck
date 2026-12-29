"""Every add-form and listing-view input carries a plain-word required label from one table; the
missing-field line uses the same words. kubectl is reached only through the one fake in
tests/conftest.py."""

import re

from page_harness import page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    ADD_ENABLE_NOTE,
    ADD_MISSING_MANY,
    ADD_NOTE_ID,
    ADD_SCRIPT,
    FIELD_LABELS,
    REQUIRED_MARK,
    build_app,
)
from portdeck.registry import FIELDS
from portdeck.settings import Settings

FORM = [k for k, _, _ in FIELDS if k != "readOnly"]
CONTROLS = ("input", "select", "textarea")


def _app(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    return build_app(
        (),
        Settings(
            port=9123,
            registry_path=f,
            discovery_contexts=("invented-ctx-east",),
            page_discovery=True,
            page_add_service=True,
        ),
        services_file=f,
        list_services=lambda c, n: (),
    )


def _elements(node):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node):
    return "".join(
        c if isinstance(c, str) else _text(c)
        for c in node["children"]
        if isinstance(c, str) or c["tag"] not in CONTROLS
    )


def _labelled(node, label=None):
    for child in node["children"]:
        if not isinstance(child, dict):
            continue
        if child["tag"] in CONTROLS:
            yield child, label
        yield from _labelled(child, child if child["tag"] == "label" else label)


def _section(tree, ident):
    found = [
        e for e in _elements(tree) if e["tag"] == "section" and e["attrs"].get("id") == ident
    ]
    assert len(found) == 1
    return found[0]


def _plain(words, control):
    assert words.strip()
    assert "_" not in words
    assert re.search(r"[a-z][A-Z]", words) is None
    assert words != control["attrs"].get("data-field")
    assert words != control["attrs"].get("id")


def test_the_label_table_follows_the_form_order():
    """Catches a label table whose keys drift from the add form's field order."""
    assert list(FIELD_LABELS) == FORM


def test_every_add_and_listing_control_has_a_plain_required_label(tmp_path, kubectl):
    """Catches an add or listing control without a plain-word label marked required."""
    tree = page_tree(served_page(_app(tmp_path)).text)
    add = [
        pair for pair in _labelled(_section(tree, "portdeck-add"))
        if "data-field" in pair[0]["attrs"]
    ]
    listing = list(_labelled(_section(tree, "portdeck-listing")))
    assert len(add) == len(FORM)
    assert len(listing) == 2
    seen = {}
    for control, label in add + listing:
        assert label is not None
        text = _text(label).strip()
        assert text.endswith(REQUIRED_MARK.strip())
        words = text.removesuffix(REQUIRED_MARK.strip()).strip()
        _plain(words, control)
        assert "required" in control["attrs"]
        assert control["attrs"]["aria-required"] == "true"
        seen[id(control)] = words
    for control, _ in add:
        attrs = control["attrs"]
        assert seen[id(control)] == FIELD_LABELS[attrs["data-field"]] == attrs["data-label"]
    by_id = {control["attrs"].get("id"): seen[id(control)] for control, _ in listing}
    assert by_id["portdeck-listing-context"] == FIELD_LABELS["context"]
    assert by_id["portdeck-listing-namespace"] == FIELD_LABELS["namespace"]
    assert kubectl.calls == []


def test_the_add_button_is_described_by_the_enable_note(tmp_path, kubectl):
    """Catches an add button whose disabled state is not explained by a visible note."""
    tree = page_tree(served_page(_app(tmp_path)).text)
    section = list(_elements(_section(tree, "portdeck-add")))
    notes = [e for e in section if e["attrs"].get("id") == ADD_NOTE_ID]
    assert len(notes) == 1
    assert notes[0]["tag"] == "p"
    assert _text(notes[0]) == ADD_ENABLE_NOTE
    buttons = [
        e for e in section
        if e["tag"] == "button" and e["attrs"].get("id") == "portdeck-add-confirm"
    ]
    assert len(buttons) == 1
    assert buttons[0]["attrs"]["aria-describedby"] == ADD_NOTE_ID
    assert "disabled" in buttons[0]["attrs"]
    assert kubectl.calls == []


def test_the_missing_line_uses_the_label_words_in_node(tmp_path, kubectl):
    """Catches a missing-field line that names fields by key instead of their label words."""
    steps = (
        '$$("#portdeck-add input[data-field]").forEach((i) => { i.value = ""; });\n'
        'await click($("#portdeck-add-preview"));\n'
        'emit({answer: $("#portdeck-add-answer").textContent, '
        'labels: $$("#portdeck-add input[data-field]").map((i) => '
        "({tag: i.parentElement.tagName, text: i.parentElement.textContent, "
        "label: i.dataset.label}))});\n"
    )
    out = run_page(_app(tmp_path), {}, steps)
    labels = out["result"]["labels"]
    assert out["result"]["answer"] == ADD_MISSING_MANY + ", ".join(e["label"] for e in labels)
    for e in labels:
        assert e["tag"] == "LABEL"
        assert e["text"].strip() == e["label"] + REQUIRED_MARK
    assert [e["label"] for e in labels] == [FIELD_LABELS[k] for k in FORM]
    assert [c for c in out["calls"] if c["method"] == "POST"] == []
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_script_holds_no_second_field_name_list():
    """Catches a hand-copied list of label words or field keys in the add script."""
    assert "missing.push(input.dataset.label);" in ADD_SCRIPT
    assert "missing.push(input.dataset.field)" not in ADD_SCRIPT
    for value in FIELD_LABELS.values():
        assert value not in ADD_SCRIPT
