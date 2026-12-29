"""The page's services-row edit form, run through tests/page_harness.py; kubectl is reached only
through the one fake in tests/conftest.py."""

import json

import pytest
from page_harness import DOC, SERVICES, page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    ADDRESS_FIELD_LABELS,
    ADDRESS_FIELDS,
    CATALOG_EVERY_MS,
    EDIT_APPLY_PATH,
    EDIT_DONE,
    EDIT_FIELD_LABELS,
    EDIT_FIELDS,
    EDIT_ID,
    EDIT_LABEL,
    EDIT_PREVIEW_PATH,
    EDIT_SAVED_AS,
    EDIT_SCRIPT,
    EDIT_UNCHANGED,
    FIELD_LABELS,
    FORWARD_PHRASES,
    READ_ONLY_MARK,
    REMOVE_LABEL,
    REMOVE_PREVIEW_PATH,
    SETTINGS_KIND_ADDRESS,
    SETTINGS_KIND_KUBERNETES,
    WRITE_UNTICKED,
    build_app,
)
from portdeck.registry import FIELDS, Service
from portdeck.settings import Settings

SITE = Service(
    name="invented-site",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=True,
    address="http://127.0.0.1:18095",
)
ALL = (*SERVICES, SITE)
ORDERS = {
    "kind": "kubernetes", "remotePort": 8080, "localPort": 18080, "readOnly": False,
    "openapiPath": "/openapi.json", "openapiFile": None, "environment": "dev",
}
BILLING = {**ORDERS, "remotePort": 8000, "localPort": 18081, "readOnly": True,
           "environment": "staging"}
SITE_SETTINGS = {
    "kind": "address", "address": "http://127.0.0.1:18095", "readOnly": True,
    "openapiPath": "/openapi.json", "openapiFile": None, "environment": "dev",
}
PREVIEWED = {"entry": '<b>invented</b>\nenvironment = "qa"', "proof": "invented-proof"}
SAVED_COPY = "services.toml.1.bak"
ROW = {"demo-orders": 0, "sample-billing": 1, "invented-site": 2}
PREVIEW = "POST " + EDIT_PREVIEW_PATH
APPLY = "POST " + EDIT_APPLY_PATH
FIELDS_JS = '$$("#portdeck-edit-fields input[data-field]")'
STATE = (
    "const state = () => ({\n"
    "  fields: " + FIELDS_JS + ".map((i) => i.dataset.field),\n"
    "  values: " + FIELDS_JS + ".map((i) => i.value),\n"
    "  types: " + FIELDS_JS + ".map((i) => i.type),\n"
    '  hidden: $("#portdeck-edit").getAttribute("hidden") !== null,\n'
    '  access: $("#portdeck-edit-access").value,\n'
    '  writeHidden: $("#portdeck-edit-write-line").getAttribute("hidden") !== null,\n'
    '  heading: $("#portdeck-edit-heading").textContent,\n'
    '  save: $("#portdeck-edit-save").disabled,\n'
    '  entry: $("#portdeck-edit-entry").textContent,\n'
    '  answer: $("#portdeck-edit-answer").textContent,\n'
    "});\n"
)


def _app(tmp_path, add=True):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=add)
    return build_app(ALL, settings, services_file=f)


def _settings_key(name: str) -> str:
    return f"GET /services/{name}/settings"


LOAD = {"GET /status": [[200, []]], **{f"GET /spec/{s.name}": [[200, DOC]] for s in ALL}}


def _routes(**extra) -> dict:
    routes = {
        **LOAD,
        _settings_key("demo-orders"): [[200, ORDERS]],
        _settings_key("sample-billing"): [[200, BILLING]],
        _settings_key("invented-site"): [[200, SITE_SETTINGS]],
        PREVIEW: [[200, PREVIEWED]],
    }
    for name, entries in extra.items():
        routes[name] = entries
    return routes


def _with_apply(name: str, **extra) -> dict:
    return _routes(**{APPLY: [[200, {"name": name, "saved": SAVED_COPY}]]}, **extra)


def _open(name: str) -> str:
    return f'await click($$("button[data-edit]")[{ROW[name]}]);\n'


def _type(field: str, value: str) -> str:
    return (
        f'await typeInto($(\'#portdeck-edit-fields input[data-field="{field}"]\'), '
        f"{json.dumps(value)});\n"
    )


def _choose(access: str) -> str:
    return f'await choose($("#portdeck-edit-access"), {json.dumps(access)});\n'


TICK = '$("#portdeck-edit-write").checked = true;\n'
UNTICK = '$("#portdeck-edit-write").checked = false;\n'
PRESS_PREVIEW = 'await click($("#portdeck-edit-preview"));\n'
PRESS_SAVE = 'await click($("#portdeck-edit-save"));\n'


def _posts(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["method"] == "POST"]


def _body(call: dict) -> dict:
    return json.loads(call["body"])


def _run(tmp_path, routes: dict, steps: str) -> dict:
    out = run_page(_app(tmp_path), routes, STATE + steps)
    assert out["unrouted"] == []
    return out


def test_each_row_has_one_edit_button_named_by_its_service(tmp_path, kubectl):
    """Fails if a Kubernetes or address row lacks its one edit button named by its service, or the
    page reads any service settings at load."""
    out = _run(tmp_path, _routes(), (
        'const buttons = $$("button[data-edit]");\n'
        'emit({labels: buttons.map((b) => b.getAttribute("aria-label")),\n'
        "  texts: buttons.map((b) => b.textContent)});\n"
    ))
    assert out["result"]["labels"] == [
        "edit demo-orders", "edit sample-billing", "edit invented-site",
    ]
    assert out["result"]["texts"] == [EDIT_LABEL] * 3
    assert [c for c in out["calls"] if c["path"].startswith("/services/")] == []
    assert kubectl.calls == []


def test_pressing_edit_reads_settings_once_and_fills_kubernetes_fields(tmp_path, kubectl):
    """Fails if pressing a Kubernetes row's edit does not read its settings once and fill exactly
    its kind's fields with the read values."""
    out = _run(tmp_path, _routes(), _open("demo-orders") + "emit(state());\n")
    gets = [c for c in out["calls"] if c["path"].startswith("/services/")]
    assert [(c["method"], c["path"]) for c in gets] == [("GET", "/services/demo-orders/settings")]
    state = out["result"]
    assert state["fields"] == list(EDIT_FIELDS[SETTINGS_KIND_KUBERNETES])
    assert state["values"] == ["demo-orders", "8080", "18080", "/openapi.json", "dev"]
    assert state["types"] == ["text", "number", "number", "text", "text"]
    assert "address" not in state["fields"]
    assert state["hidden"] is False
    assert state["access"] == "read-write"
    assert "demo-orders" in state["heading"]
    assert kubectl.calls == []


def test_an_address_row_fills_only_address_fields(tmp_path, kubectl):
    """Fails if an address row's form holds any Kubernetes field or opens other than read-only."""
    out = _run(tmp_path, _routes(), _open("invented-site") + "emit(state());\n")
    state = out["result"]
    assert state["fields"] == list(EDIT_FIELDS[SETTINGS_KIND_ADDRESS])
    for field in ("context", "namespace", "target", "remotePort", "localPort"):
        assert field not in state["fields"]
    assert state["values"] == ["invented-site", "http://127.0.0.1:18095", "/openapi.json", "dev"]
    assert state["access"] == "read-only"
    assert kubectl.calls == []


def test_a_second_edit_reuses_the_one_form(tmp_path, kubectl):
    """Fails if a second press adds a second form or keeps the first service's fields."""
    out = _run(tmp_path, _routes(), (
        _open("demo-orders") + _open("invented-site")
        + 'emit({...state(), forms: $$("#portdeck-edit").length});\n'
    ))
    assert out["result"]["forms"] == 1
    assert out["result"]["fields"] == list(EDIT_FIELDS[SETTINGS_KIND_ADDRESS])
    assert [c["path"] for c in out["calls"] if c["path"].startswith("/services/")] == [
        "/services/demo-orders/settings", "/services/invented-site/settings",
    ]
    assert kubectl.calls == []


def test_save_starts_disabled(tmp_path, kubectl):
    """Fails if save is enabled before any preview."""
    out = _run(tmp_path, _routes(), _open("demo-orders") + "emit(state());\n")
    assert out["result"]["save"] is True
    assert kubectl.calls == []


def test_write_box_shows_only_while_read_write(tmp_path, kubectl):
    """Fails if the write-methods box shows while read-only is chosen, or hides while read-write
    is."""
    out = _run(tmp_path, _routes(), (
        _open("sample-billing") + "const seen = [state().writeHidden];\n"
        + _choose("read-write") + "seen.push(state().writeHidden);\n"
        + _choose("read-only") + "seen.push(state().writeHidden);\n"
        + "emit(seen);\n"
    ))
    assert out["result"] == [True, False, True]
    assert kubectl.calls == []


def test_the_form_has_exactly_one_answer_line(tmp_path):
    """Fails if the edit form has other than one answer line, or it is not a status."""
    tree = page_tree(served_page(_app(tmp_path)).text)

    def elements(node):
        for child in node["children"]:
            if isinstance(child, dict):
                yield child
                yield from elements(child)

    (section,) = [e for e in elements(tree) if e["attrs"].get("id") == EDIT_ID]
    answers = [e for e in elements(section) if e["attrs"].get("id", "").endswith("-answer")]
    assert len(answers) == 1
    assert answers[0]["attrs"]["role"] == "status"


def test_serve_page_is_unchanged(tmp_path, monkeypatch):
    """Fails if the serve shape, with the setting on, serves any byte other than the setting-off
    page, or carries the edit form."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: "invented-token")
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    on = served_page(build_app(ALL, Settings(port=9123, registry_path=f, page_add_service=True)))
    off = served_page(build_app(ALL, Settings(port=9123, registry_path=f, page_add_service=False)))
    assert on.content == off.content
    assert EDIT_ID not in on.text


def test_switch_off_under_up_has_no_edit(tmp_path, kubectl):
    """Fails if up with the setting off serves the edit form or gives any row an edit button."""
    app = _app(tmp_path, add=False)
    assert EDIT_ID not in served_page(app).text
    out = run_page(app, LOAD,'emit($$("button[data-edit]").length);\n')
    assert out["result"] == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_preview_shows_answered_text_literally(tmp_path, kubectl):
    """Fails if preview sends other than the changed value, or shows the answered entry as
    markup."""
    out = _run(tmp_path, _routes(), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW
        + 'emit({...state(), children: $("#portdeck-edit-entry").children.length});\n'
    ))
    (preview,) = _posts(out)
    assert preview["path"] == EDIT_PREVIEW_PATH
    assert _body(preview) == {"name": "sample-billing", "values": {"environment": "qa"}}
    assert out["result"]["entry"] == PREVIEWED["entry"]
    assert out["result"]["children"] == 0
    assert kubectl.calls == []


def test_a_successful_preview_enables_save(tmp_path, kubectl):
    """Fails if save stays disabled after an answered preview."""
    out = _run(tmp_path, _routes(), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW + "emit(state());\n"
    ))
    assert out["result"]["save"] is False
    assert kubectl.calls == []


@pytest.mark.parametrize("change", ["field", "access"])
def test_any_change_after_preview_disables_save(tmp_path, kubectl, change):
    """Fails if a field or access change after a preview leaves save enabled or the entry shown."""
    after = _type("environment", "qb") if change == "field" else _choose("read-write")
    out = _run(tmp_path, _routes(), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW + after
        + "emit(state());\n"
    ))
    assert out["result"]["save"] is True
    assert out["result"]["entry"] == ""
    assert kubectl.calls == []


def test_save_sends_the_previewed_change_with_its_proof(tmp_path, kubectl):
    """Fails if save sends other than the previewed change with the answered proof."""
    out = _run(tmp_path, _with_apply("sample-billing"), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW + PRESS_SAVE
    ))
    posts = _posts(out)
    assert [p["path"] for p in posts] == [EDIT_PREVIEW_PATH, EDIT_APPLY_PATH]
    assert _body(posts[1]) == {
        "name": "sample-billing", "values": {"environment": "qa"}, "proof": "invented-proof",
    }
    assert kubectl.calls == []


def test_a_successful_save_writes_one_answer_line(tmp_path, kubectl):
    """Fails if a successful save answers other than the saved name and the kept copy."""
    out = _run(tmp_path, _with_apply("sample-billing"), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW + PRESS_SAVE
        + "emit(state());\n"
    ))
    assert out["result"]["answer"] == EDIT_DONE + "sample-billing" + EDIT_SAVED_AS + SAVED_COPY
    assert kubectl.calls == []


def test_save_updates_the_row_in_place(tmp_path, kubectl):
    """Fails if a save does not update the row's first cell, environment and read-only mark in
    place, keeps no edit button, or sends any request after the apply."""
    steps = (
        _open("invented-site") + _type("address", "http://127.0.0.1:18096")
        + _type("environment", "qa") + _choose("read-write") + TICK + PRESS_PREVIEW + PRESS_SAVE
        + 'const first = $$("#portdeck-catalog tbody tr")[2]'
        + ".querySelector('td[data-col=\"namespace\"]');\n"
        + 'const env = $$("#portdeck-catalog tbody tr")[2]'
        + ".querySelector('td[data-col=\"environment\"]');\n"
        + 'emit({first: cellText(2, "namespace"), title: first.getAttribute("title"),\n'
        + '  env: cellText(2, "environment"),\n'
        + '  buttons: env.querySelectorAll("button[data-edit]").length});\n'
    )
    out = _run(tmp_path, _with_apply("invented-site"), steps)
    posts = _posts(out)
    apply = _body(posts[-1])
    assert apply["values"] == {
        "address": "http://127.0.0.1:18096", "environment": "qa", "readOnly": False,
    }
    assert apply["confirmWrite"] is True
    assert out["result"] == {
        "first": "127.0.0.1:18096", "title": "http://127.0.0.1:18096",
        "env": "qa " + EDIT_LABEL + " " + REMOVE_LABEL, "buttons": 1,
    }
    assert out["calls"][-1]["path"] == EDIT_APPLY_PATH
    assert kubectl.calls == []


def test_save_keeps_the_read_only_mark(tmp_path, kubectl):
    """Fails if a read-only service's saved row loses its read-only mark."""
    out = _run(tmp_path, _with_apply("sample-billing"), (
        _open("sample-billing") + _type("environment", "qa") + PRESS_PREVIEW + PRESS_SAVE
        + 'emit(cellText(1, "environment"));\n'
    ))
    assert out["result"] == "qa " + READ_ONLY_MARK + " " + EDIT_LABEL + " " + REMOVE_LABEL
    assert kubectl.calls == []


def test_a_refused_save_changes_no_row(tmp_path, kubectl):
    """Fails if a refused save shows other than its first line or changes any row."""
    titles = (
        '$$("#portdeck-catalog tbody tr").map((r) => r.querySelectorAll("td[data-col]")'
        '.map((c) => c.getAttribute("title")))'
    )
    steps = (
        f"const before = {{texts: rowTexts(), titles: {titles}}};\n"
        + _open("invented-site") + _type("address", "http://127.0.0.1:18096")
        + _type("environment", "qa") + PRESS_PREVIEW + PRESS_SAVE
        + f"emit({{before, after: {{texts: rowTexts(), titles: {titles}}}, state: state()}});\n"
    )
    routes = _routes(**{APPLY: [[409, "refused: changed: invented\nsecond"]]})
    out = _run(tmp_path, routes, steps)
    result = out["result"]
    assert result["state"]["answer"] == "refused: changed: invented"
    assert result["after"] == result["before"]
    assert kubectl.calls == []


def test_read_write_needs_the_box(tmp_path, kubectl):
    """Fails if read-write without the box ticked sends a preview or a save, or with it ticked the
    preview lacks readOnly false and confirmWrite."""
    unticked = _run(tmp_path, _routes(), (
        _open("sample-billing") + _choose("read-write") + PRESS_PREVIEW + "emit(state());\n"
    ))
    assert unticked["result"]["answer"] == WRITE_UNTICKED
    assert _posts(unticked) == []
    ticked = _run(tmp_path, _with_apply("sample-billing"), (
        _open("sample-billing") + _choose("read-write") + TICK + PRESS_PREVIEW
        + UNTICK + PRESS_SAVE + "emit(state());\n"
    ))
    (preview,) = _posts(ticked)
    assert _body(preview) == {
        "name": "sample-billing", "values": {"readOnly": False}, "confirmWrite": True,
    }
    assert ticked["result"]["answer"] == WRITE_UNTICKED
    assert kubectl.calls == []


def test_an_unchanged_form_sends_nothing(tmp_path, kubectl):
    """Fails if a preview with nothing changed sends a request or answers other than unchanged."""
    out = _run(tmp_path, _routes(), _open("sample-billing") + PRESS_PREVIEW + "emit(state());\n")
    assert out["result"]["answer"] == EDIT_UNCHANGED
    assert _posts(out) == []
    assert kubectl.calls == []


def test_a_refused_settings_read_shows_its_line(tmp_path, kubectl):
    """Fails if a refused settings read does not show its line or still fills fields."""
    routes = _routes(**{_settings_key("demo-orders"): [[404, "unknown service: demo-orders"]]})
    out = _run(tmp_path, routes, _open("demo-orders") + "emit(state());\n")
    assert out["result"]["answer"] == "unknown service: demo-orders"
    assert out["result"]["fields"] == []
    assert kubectl.calls == []


def test_markup_in_values_stays_text(tmp_path, kubectl):
    """Fails if a read or saved value is put on the page as markup."""
    routes = _with_apply("sample-billing", **{
        _settings_key("sample-billing"): [[200, {**BILLING, "environment": "<i>x</i>"}]],
    })
    out = _run(tmp_path, routes, (
        _open("sample-billing") + "const read = state().values[4];\n"
        + _type("environment", "<b>y</b>") + PRESS_PREVIEW + PRESS_SAVE
        + 'const row = $$("#portdeck-catalog tbody tr")[1];\n'
        + 'emit({read, env: cellText(1, "environment"), bold: row.querySelectorAll("b").length});\n'
    ))
    assert out["result"]["read"] == "<i>x</i>"
    assert out["result"]["env"].startswith("<b>y</b>")
    assert out["result"]["bold"] == 0
    assert kubectl.calls == []


def test_the_script_writes_no_markup():
    """Fails if the edit script uses any markup sink."""
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in EDIT_SCRIPT


def test_edit_fields_come_from_the_add_forms():
    """Fails if an edit field or its label is not one of the add forms' own."""
    keys = {key for key, _, _ in FIELDS}
    assert set(EDIT_FIELDS[SETTINGS_KIND_KUBERNETES]) <= keys
    assert set(EDIT_FIELDS[SETTINGS_KIND_ADDRESS]) <= set(ADDRESS_FIELDS)
    for key, label in EDIT_FIELD_LABELS.items():
        assert label in (FIELD_LABELS.get(key), ADDRESS_FIELD_LABELS.get(key))


RENAMED = "demo-renamed"
STATES = {
    "demo-orders": "not-started", "sample-billing": "not-started", "invented-site": "running",
}
NAMES_JS = "$$('#portdeck-catalog td[data-col=\"service\"]').map((c) => c.textContent)"


def _live_app(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True, page_forward=True)
    return build_app(
        ALL, settings, live=dict, page_forward=(lambda s: None, lambda s: None), services_file=f,
    )


def _status(old: str | None = None) -> list:
    """One GET /status answer; with old given, that service answers under the new name."""
    return [200, [
        {"name": RENAMED if name == old else name, "state": state, "reason": "invented " + state}
        for name, state in STATES.items()
    ]]


def _rename_routes(old: str, stale: int = 2, **extra) -> dict:
    """Routes for a saved rename; the first `stale` status reads still list the old names."""
    return _with_apply(RENAMED, **{
        "GET /status": [_status()] * stale + [_status(old)],
        f"GET /spec/{RENAMED}": [[200, DOC]],
        **extra,
    })


def _rename(old: str) -> str:
    box = "" if old == "invented-site" else TICK
    return _open(old) + _type("name", RENAMED) + box + PRESS_PREVIEW


def _status_reads(out: dict) -> int:
    return len([c for c in out["calls"] if c["path"] == "/status"])


@pytest.mark.parametrize("name", ["demo-orders", "invented-site"])
def test_the_form_opens_with_one_name_field(tmp_path, kubectl, name):
    """Fails if either kind's form lacks its one text name field holding the current name."""
    out = run_page(_live_app(tmp_path), _routes(), (
        _open(name) + "emit($$('#portdeck-edit-fields input[data-field=\"name\"]')"
        + ".map((i) => [i.type, i.value]));\n"
    ))
    assert out["result"] == [["text", name]]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_name_change_previews_and_changes_no_row(tmp_path, kubectl):
    """Fails if a name change previews other than the new name, saves early or changes a row."""
    out = run_page(_live_app(tmp_path), _routes(), (
        STATE + "const before = rowTexts();\n" + _rename("demo-orders")
        + "emit({before, after: rowTexts(), state: state()});\n"
    ))
    (preview,) = _posts(out)
    assert preview["path"] == EDIT_PREVIEW_PATH
    assert _body(preview) == {
        "name": "demo-orders", "values": {"name": RENAMED}, "confirmWrite": True,
    }
    assert out["result"]["state"]["entry"] == PREVIEWED["entry"]
    assert out["result"]["after"] == out["result"]["before"]
    assert out["unrouted"] == []
    assert kubectl.calls == []


@pytest.mark.parametrize(("old", "shown"), [
    ("demo-orders", FORWARD_PHRASES["not-started"]),
    ("invented-site", "Address is answering"),
])
def test_a_saved_rename_keeps_the_row_in_its_place(tmp_path, kubectl, old, shown):
    """Fails if a saved rename moves the row, lacks its state or heading, or reloads the page."""
    out = run_page(_live_app(tmp_path), _rename_routes(old), (
        STATE + _rename(old) + PRESS_SAVE
        + f"emit({{names: {NAMES_JS}, slugs: configs.map((c) => c.slug),\n"
        + "  heading: state().heading,\n"
        + f'  shown: partText({ROW[old]}, "forward", "state"),\n'
        + f'  reason: partText({ROW[old]}, "forward", "reason")}});\n'
    ))
    expected = [RENAMED if s.name == old else s.name for s in ALL]
    assert out["result"]["names"] == expected
    assert out["result"]["slugs"] == expected
    assert out["result"]["shown"] == shown
    assert out["result"]["reason"] == "invented " + STATES[old]
    assert out["result"]["heading"].endswith(": " + RENAMED)
    assert "/" not in [c["path"] for c in out["calls"]]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_renamed_rows_buttons_use_the_new_name(tmp_path, kubectl):
    """Fails if a renamed row keeps its remove confirmation, or a button or address its old name."""
    routes = _rename_routes("demo-orders", **{
        "POST " + REMOVE_PREVIEW_PATH: [[200, PREVIEWED]],
        _settings_key(RENAMED): [[200, ORDERS]],
        f"GET /calls/{RENAMED}": [[200, []]],
        f"POST /forward/{RENAMED}/start": [[200, "invented start answer"]],
    })
    out = run_page(_live_app(tmp_path), routes, (
        'const confirmations = () => $$("#portdeck-catalog tr[data-remove-row]").length;\n'
        'const row = $$("#portdeck-catalog tbody tr")[0];\n'
        'await click(row.querySelector("button[data-remove]"));\n'
        "const open = confirmations();\n"
        + _rename("demo-orders") + PRESS_SAVE
        + "const left = confirmations();\n"
        'const label = (b) => b.getAttribute("aria-label");\n'
        'const labels = row.querySelectorAll("button").map(label);\n'
        'for (const start of ["edit ", "remove ", "recent calls ", "start "]) {\n'
        '  await click(row.querySelectorAll("button").find((b) => label(b).startsWith(start)));\n'
        "}\n"
        "emit({open, left, labels});\n"
    ), url_hash="#view=demo-orders")
    assert out["result"]["open"] == 1
    assert out["result"]["left"] == 0
    assert [n for n in out["result"]["labels"] if not n.endswith(" " + RENAMED)] == []
    applied = [c["path"] for c in out["calls"]].index(EDIT_APPLY_PATH)
    after = [c for c in out["calls"][applied + 1:] if c["path"] != "/status"]
    assert [(c["method"], c["path"]) for c in after] == [
        ("GET", f"/services/{RENAMED}/settings"),
        ("POST", REMOVE_PREVIEW_PATH),
        ("GET", f"/calls/{RENAMED}"),
        ("POST", f"/forward/{RENAMED}/start"),
    ]
    assert _body(after[1]) == {"name": RENAMED}
    assert "view=" + RENAMED in out["replaced"][-1].lstrip("#").split("&")
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_taken_name_shows_one_line_and_changes_nothing(tmp_path, kubectl):
    """Fails if a refused rename shows more than its first line, enables save or changes a row."""
    line = "refused: invalid: invented duplicate name sample-billing"
    out = run_page(_live_app(tmp_path), _routes(**{PREVIEW: [[422, line + "\nsecond"]]}), (
        STATE + "const before = rowTexts();\n" + _open("demo-orders")
        + _type("name", "sample-billing") + TICK + PRESS_PREVIEW
        + "emit({before, after: rowTexts(), state: state()});\n"
    ))
    (preview,) = _posts(out)
    assert preview["path"] == EDIT_PREVIEW_PATH
    assert _body(preview)["values"] == {"name": "sample-billing"}
    assert out["result"]["state"]["answer"] == line
    assert out["result"]["state"]["save"] is True
    assert out["result"]["after"] == out["result"]["before"]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_late_status_keeps_one_row_and_one_poll(tmp_path, kubectl):
    """Fails if a status read with the old name disturbs the row, or a second poll runs."""
    routes = _rename_routes("demo-orders", stale=3)
    seen = f'seen.push({{names: {NAMES_JS}, state: partText(0, "forward", "state")}});\n'
    steps = "const seen = [];\n" + _rename("demo-orders") + PRESS_SAVE + seen
    saved = run_page(_live_app(tmp_path), routes, steps)
    ticked = run_page(_live_app(tmp_path), routes, (
        steps + f"await tick({CATALOG_EVERY_MS});\n" + seen + "emit(seen);\n"
    ))
    late, shown = ticked["result"]
    assert late["names"] == shown["names"] == [RENAMED, "sample-billing", "invented-site"]
    assert late["state"] != FORWARD_PHRASES["not-started"]
    assert shown["state"] == FORWARD_PHRASES["not-started"]
    assert _status_reads(saved) == 3
    assert _status_reads(ticked) == 4
    assert saved["unrouted"] == ticked["unrouted"] == []
    assert kubectl.calls == []


def test_a_saved_rename_and_label_carry_their_new_titles(tmp_path, kubectl):
    """Fails if an edit leaves a stale title on the service or environment value."""
    out = run_page(_live_app(tmp_path), _rename_routes("demo-orders"), (
        _open("demo-orders") + _type("name", RENAMED) + _type("environment", "qa two")
        + TICK + PRESS_PREVIEW + PRESS_SAVE
        + 'const row = $$("#portdeck-catalog tbody tr")[0];\n'
        + 'const env = catalogCell(row, "environment").querySelector("span[title]");\n'
        + 'emit({service: catalogCell(row, "service").getAttribute("title"),\n'
        + '  environment: env.getAttribute("title")});\n'
    ))
    assert out["result"] == {"service": RENAMED, "environment": "qa two"}
    assert out["unrouted"] == []
    assert kubectl.calls == []
