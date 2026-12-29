"""The page's services-row remove button, run through tests/page_harness.py; kubectl is reached
only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    EDIT_LABEL,
    EMPTY_CARD_BUTTON,
    EMPTY_CARD_BUTTON_ID,
    EMPTY_CARD_ID,
    EMPTY_CARD_LINE,
    EMPTY_CARD_TITLE,
    EMPTY_MESSAGE,
    LOAD_UNREACHABLE,
    REMOVE_APPLY_PATH,
    REMOVE_CANCEL_LABEL,
    REMOVE_CONFIRM_LABEL,
    REMOVE_DONE,
    REMOVE_LABEL,
    REMOVE_NOTICE_ELEMENT,
    REMOVE_NOTICE_ID,
    REMOVE_PREVIEW_PATH,
    REMOVE_SAVED_AS,
    REMOVE_SCRIPT,
    SUMMARY_RUNNING,
    SUMMARY_SERVICES,
    TAB_COUNT_CLASS,
    build_app,
)
from portdeck.registry import Service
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
LOAD = {"GET /status": [[200, []]], **{f"GET /spec/{s.name}": [[200, DOC]] for s in ALL}}
SHOWN = {"entry": '<b>invented</b>\nname = "demo-orders"', "proof": "invented-proof"}
PREVIEW = "POST " + REMOVE_PREVIEW_PATH
APPLY = "POST " + REMOVE_APPLY_PATH
APPLIED = [[200, {"name": "demo-orders", "saved": "services.toml.1.bak"}]]
SNAP = (
    'const ATTRS = ["data-col", "data-label", "title", "disabled", "aria-label", "data-edit",\n'
    '  "data-remove", "data-kind", "type", "data-part", "hidden"];\n'
    "const walk = (el) => [el.tagName, ATTRS.map((n) => el.getAttribute(n)),\n"
    "  el.children.map(walk)];\n"
    'const snap = () => ({texts: rowTexts(), tree: $$("#portdeck-catalog tbody tr").map(walk)});\n'
)
ROW0 = 'const row0 = () => $$("#portdeck-catalog tbody tr")[0];\n'
PANEL0 = 'const panel0 = () => $(\'tr[data-remove-row="demo-orders"]\');\n'
PRESS_REMOVE = 'await click(row0().querySelector("button[data-remove]"));\n'
PRESS_CONFIRM = 'await click(panel0().querySelector("button[data-remove-confirm]"));\n'
PRESS_CANCEL = 'await click(panel0().querySelector("button[data-remove-cancel]"));\n'
ANSWER = 'panel0().querySelector("span[data-remove-answer]")'


def _app(tmp_path, add=True, services=ALL):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=add)
    return build_app(services, settings, services_file=f)


def _routes(**extra) -> dict:
    return {**LOAD, PREVIEW: [[200, SHOWN]], **extra}


def _posts(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["method"] == "POST"]


def _body(call: dict) -> dict:
    return json.loads(call["body"])


def _run(tmp_path, routes: dict, steps: str, services=ALL) -> dict:
    out = run_page(_app(tmp_path, services=services), routes, ROW0 + PANEL0 + steps)
    assert out["unrouted"] == []
    return out


def _shape(out: dict) -> list[tuple]:
    return [(c["method"], c["path"], c["body"]) for c in out["calls"]]


def _applies(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["path"] == REMOVE_APPLY_PATH]


def test_each_row_has_one_remove_button_after_edit(tmp_path, kubectl):
    """Fails if any row lacks its one remove button named by its service, the button does not
    follow the edit button in the environment cell, or the page calls a services route at load."""
    out = _run(tmp_path, _routes(), (
        'const buttons = $$("button[data-remove]");\n'
        'emit({labels: buttons.map((b) => b.getAttribute("aria-label")),\n'
        "  texts: buttons.map((b) => b.textContent),\n"
        '  env: cellText(0, "environment")});\n'
    ))
    assert out["result"] == {
        "labels": ["remove demo-orders", "remove sample-billing", "remove invented-site"],
        "texts": [REMOVE_LABEL] * 3,
        "env": "dev " + EDIT_LABEL + " " + REMOVE_LABEL,
    }
    assert [c for c in out["calls"] if c["path"].startswith("/services/")] == []
    assert kubectl.calls == []


def test_first_press_sends_only_the_preview(tmp_path, kubectl):
    """Fails if the first remove press sends anything but one preview carrying only the name, or
    sends the removal itself."""
    out = _run(tmp_path, _routes(), PRESS_REMOVE)
    posts = _posts(out)
    assert len(posts) == 1
    assert posts[0]["path"] == REMOVE_PREVIEW_PATH
    assert _body(posts[0]) == {"name": "demo-orders"}
    assert _applies(out) == []
    assert kubectl.calls == []


def test_press_shows_entry_confirm_and_cancel_in_the_row(tmp_path, kubectl):
    """Fails if the pressed row does not show the answered entry as plain text, a confirm button
    named by its service and a cancel button, keeps its remove button pressable, or another row
    shows a remove panel."""
    out = _run(tmp_path, _routes(), PRESS_REMOVE + (
        'const entry = panel0().querySelector("pre[data-remove-entry]");\n'
        "emit({entry: entry.textContent, children: entry.children.length,\n"
        '  confirm: panel0().querySelector("button[data-remove-confirm]").textContent,\n'
        '  cancel: panel0().querySelector("button[data-remove-cancel]").textContent,\n'
        '  disabled: row0().querySelector("button[data-remove]").disabled,\n'
        '  panels: $$("tr[data-remove-row]").length});\n'
    ))
    assert out["result"] == {
        "entry": SHOWN["entry"],
        "children": 0,
        "confirm": REMOVE_CONFIRM_LABEL + "demo-orders",
        "cancel": REMOVE_CANCEL_LABEL,
        "disabled": True,
        "panels": 1,
    }
    assert kubectl.calls == []


def test_a_second_remove_press_sends_no_second_preview(tmp_path, kubectl):
    """Fails if pressing remove twice on one row sends a second preview."""
    out = _run(tmp_path, _routes(), PRESS_REMOVE + PRESS_REMOVE)
    assert len(_posts(out)) == 1
    assert kubectl.calls == []


def test_cancel_sends_nothing_and_restores_the_row(tmp_path, kubectl):
    """Fails if cancel sends any call, or leaves the table differing from before the remove press
    in any text, element or attribute."""
    pressed = _run(tmp_path, _routes(), PRESS_REMOVE)
    out = _run(tmp_path, _routes(), SNAP + (
        "const before = snap();\n"
        + PRESS_REMOVE
        + "const middle = snap();\n"
        + PRESS_CANCEL
        + "emit({before, middle, after: snap()});\n"
    ))
    assert out["result"]["after"] == out["result"]["before"]
    assert out["result"]["middle"] != out["result"]["before"]
    assert _shape(out) == _shape(pressed)
    assert _applies(out) == []
    assert kubectl.calls == []


def test_confirm_sends_the_removal_once_with_the_proof(tmp_path, kubectl):
    """Fails if confirm does not send exactly one removal after the preview, carrying the name and
    the proof copied unchanged from the preview answer."""
    out = _run(tmp_path, _routes(**{APPLY: APPLIED}), PRESS_REMOVE + PRESS_CONFIRM)
    posts = _posts(out)
    assert [c["path"] for c in posts] == [REMOVE_PREVIEW_PATH, REMOVE_APPLY_PATH]
    assert _body(posts[1]) == {"name": "demo-orders", "proof": "invented-proof"}
    assert kubectl.calls == []


def test_double_confirm_sends_one_removal(tmp_path, kubectl):
    """Fails if pressing confirm again, before or after the first answer, sends a second
    removal."""
    out = _run(tmp_path, _routes(**{APPLY: APPLIED}), PRESS_REMOVE + (
        'const c = panel0().querySelector("button[data-remove-confirm]");\n'
        "click(c);\n"
        "await click(c);\n"
        "await click(c);\n"
    ))
    assert len(_applies(out)) == 1
    assert kubectl.calls == []


def test_success_takes_the_row_out_and_updates_the_counts(tmp_path, kubectl):
    """Fails if a successful removal leaves its row, or does not lower the summary line and the
    services count without a reload, or shows the empty card while rows remain."""
    count = json.dumps(f'span[class="{TAB_COUNT_CLASS}"]')
    out = _run(tmp_path, _routes(**{APPLY: APPLIED}), PRESS_REMOVE + PRESS_CONFIRM + (
        'emit({names: rowTexts().map((_, i) => cellText(i, "service")),\n'
        '  summary: $("#portdeck-summary").textContent,\n'
        "  count: $(" + count + ").textContent,\n"
        "  hidden: $(" + json.dumps("#" + EMPTY_CARD_ID) + ').getAttribute("hidden") !== null});\n'
    ))
    assert out["result"] == {
        "names": ["sample-billing", "invented-site"],
        "summary": SUMMARY_SERVICES + "2" + SUMMARY_RUNNING + "0",
        "count": "2",
        "hidden": True,
    }
    assert kubectl.calls == []


def test_removing_the_last_row_shows_the_empty_card(tmp_path, kubectl):
    """Fails if removing the only row leaves a row or the table shown, keeps the empty card hidden,
    or does not bring the summary line to zero."""
    routes = {
        "GET /status": [[200, []]],
        f"GET /spec/{SERVICES[0].name}": [[200, DOC]],
        PREVIEW: [[200, SHOWN]],
        APPLY: APPLIED,
    }
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_CONFIRM + (
        "emit({rows: rowTexts(),\n"
        "  card: $(" + json.dumps("#" + EMPTY_CARD_ID) + ').getAttribute("hidden"),\n'
        '  table: $("#portdeck-catalog table").getAttribute("hidden") !== null,\n'
        '  summary: $("#portdeck-summary").textContent});\n'
    ), services=(SERVICES[0],))
    assert out["result"] == {
        "rows": [],
        "card": None,
        "table": True,
        "summary": SUMMARY_SERVICES + "0" + SUMMARY_RUNNING + "0",
    }
    assert kubectl.calls == []


def test_status_poll_after_removal_writes_the_right_row(tmp_path, kubectl):
    """Fails if, after a removal, the next status poll writes a service's state into another row or
    the poller stops on a page script error."""
    running = [{"name": "sample-billing", "state": "running", "reason": ""}]
    routes = _routes(**{"GET /status": [[200, []], [200, running]], APPLY: APPLIED})
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_CONFIRM + (
        "await tick(" + str(CATALOG_EVERY_MS) + ");\n"
        "emit({title: row0().querySelector('td[data-col=\"forward\"]').getAttribute(\"title\"),\n"
        '  name: cellText(0, "service")});\n'
    ))
    assert out["result"] == {"title": "running", "name": "sample-billing"}
    assert kubectl.calls == []


def test_a_refused_removal_keeps_the_row_and_shows_one_line(tmp_path, kubectl):
    """Fails if a refused removal takes the row out, shows more than the refusal's first line, or
    lets a further confirm press send a second removal."""
    routes = _routes(**{APPLY: [[409, "refused: changed: invented\nsecond"]]})
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_CONFIRM + (
        "const answer = " + ANSWER + ".textContent;\n"
        + PRESS_CONFIRM
        + 'emit({names: catalogRows().map((r) => catalogCell(r, "service").textContent),\n'
        + "  answer});\n"
    ))
    assert out["result"] == {
        "names": ["demo-orders", "sample-billing", "invented-site"],
        "answer": "refused: changed: invented",
    }
    assert len(_applies(out)) == 1
    assert kubectl.calls == []


def test_a_refused_preview_shows_its_line_and_no_confirm(tmp_path, kubectl):
    """Fails if a refused preview shows more than its first line, offers a confirm button, sends a
    removal, or cancel does not put the row back as it was."""
    routes = _routes(**{PREVIEW: [[404, "refused: unknown: invented\nsecond"]]})
    out = _run(tmp_path, routes, SNAP + (
        "const before = snap();\n"
        + PRESS_REMOVE
        + "const answer = " + ANSWER + ".textContent;\n"
        + 'const confirm = panel0().querySelector("button[data-remove-confirm]");\n'
        + PRESS_CANCEL
        + "emit({answer, confirm, before, after: snap()});\n"
    ))
    result = out["result"]
    assert result["answer"] == "refused: unknown: invented"
    assert result["confirm"] is None
    assert result["after"] == result["before"]
    assert _applies(out) == []
    assert kubectl.calls == []


def test_an_unreachable_preview_shows_the_unreachable_line(tmp_path, kubectl):
    """Fails if a preview that gets no answer shows anything but the unreachable line, or offers a
    confirm button."""
    out = run_page(_app(tmp_path), LOAD, ROW0 + PANEL0 + PRESS_REMOVE + (
        "emit({answer: " + ANSWER + ".textContent,\n"
        '  confirm: panel0().querySelector("button[data-remove-confirm]")});\n'
    ))
    assert out["unrouted"] == [PREVIEW]
    assert out["result"] == {"answer": LOAD_UNREACHABLE, "confirm": None}
    assert kubectl.calls == []


def test_serve_page_is_unchanged(tmp_path, monkeypatch):
    """Fails if the serve shape, with the setting on, serves any byte other than the setting-off
    page, or carries the remove script or any remove button."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: "invented-token")
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    on = served_page(build_app(ALL, Settings(port=9123, registry_path=f, page_add_service=True)))
    off = served_page(build_app(ALL, Settings(port=9123, registry_path=f, page_add_service=False)))
    assert on.content == off.content
    assert "portdeck-remove-script" not in on.text
    assert "data-remove" not in on.text


def test_switch_off_under_up_has_no_remove(tmp_path, kubectl):
    """Fails if up with the setting off serves the remove script or gives any row a remove
    button."""
    app = _app(tmp_path, add=False)
    assert "portdeck-remove-script" not in served_page(app).text
    out = run_page(app, LOAD, 'emit($$("button[data-remove]").length);\n')
    assert out["result"] == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_script_writes_no_markup():
    """Fails if the remove script uses any markup sink, so answered text could become markup."""
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in REMOVE_SCRIPT


def test_the_remove_answer_line_is_a_polite_status(tmp_path, kubectl):
    """Fails if the row's remove answer line is not announced as a polite status."""
    routes = _routes(**{PREVIEW: [[404, "refused: unknown: invented\nsecond"]]})
    out = _run(tmp_path, routes, PRESS_REMOVE + (
        "const answer = " + ANSWER + ";\n"
        'emit({role: answer.getAttribute("role"), live: answer.getAttribute("aria-live")});\n'
    ))
    assert out["result"] == {"role": "status", "live": "polite"}
    assert kubectl.calls == []


def test_the_design_records_the_remove_button():
    """Fails if docs/DESIGN.md does not record the row remove button, its confirm step, or that
    appended rows gain no remove button."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    flat = " ".join(design.read_text().split())
    assert "each services table row also gains a `remove` button" in flat
    assert "`confirm remove {service}`" in flat
    assert "A row the add form appends gains no remove button" in flat


NOTICE = '$("#portdeck-remove-answer")'


def test_success_leaves_a_notice_naming_the_removed_service(tmp_path, kubectl):
    """Fails if a successful removal does not leave, outside every row, a notice naming the
    removed service and the earlier file kept."""
    out = _run(tmp_path, _routes(**{APPLY: APPLIED}), PRESS_REMOVE + PRESS_CONFIRM + (
        'emit({names: rowTexts().map((_, i) => cellText(i, "service")),\n'
        "  notice: " + NOTICE + ".textContent,\n"
        '  inRows: $$("#portdeck-catalog tbody tr")\n'
        '    .filter((r) => r.querySelector("#portdeck-remove-answer") !== null).length});\n'
    ))
    assert out["result"] == {
        "names": ["sample-billing", "invented-site"],
        "notice": REMOVE_DONE + "demo-orders" + REMOVE_SAVED_AS + "services.toml.1.bak",
        "inRows": 0,
    }
    assert kubectl.calls == []


def test_a_refused_removal_writes_no_notice(tmp_path, kubectl):
    """Fails if a refused removal writes anything into the notice line."""
    routes = _routes(**{APPLY: [[409, "refused: changed: invented\nsecond"]]})
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_CONFIRM + (
        "emit(" + NOTICE + ".textContent);\n"
    ))
    assert out["result"] == ""
    assert kubectl.calls == []


def test_the_notice_line_is_served_after_the_services_table(tmp_path):
    """Fails if the notice line is not served after the services table inside the services
    section, or is not a polite status."""
    s = served_page(_app(tmp_path)).text
    c = s[s.index('<section id="portdeck-catalog">'):]
    assert c.index("</table>") < c.index(REMOVE_NOTICE_ELEMENT) < c.index("</section>")
    assert s.count(REMOVE_NOTICE_ID) == 2
    assert 'role="status" aria-live="polite"' in REMOVE_NOTICE_ELEMENT


def test_no_notice_line_without_the_remove_script(tmp_path, monkeypatch):
    """Fails if the serve shape, or up with the setting off, serves the notice line."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: "invented-token")
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    serve = served_page(build_app(ALL, Settings(port=9123, registry_path=f, page_add_service=True)))
    assert REMOVE_NOTICE_ID not in serve.text
    assert REMOVE_NOTICE_ID not in served_page(_app(tmp_path, add=False)).text


def test_the_design_records_the_remove_notice():
    """Fails if docs/DESIGN.md does not record the notice line a successful removal leaves."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    flat = " ".join(design.read_text().split())
    assert (
        "A successful removal also writes `service removed: {service}; earlier file kept as"
        " {file}` in a notice line after the services table, outside every row, so it stays"
        " after the row is gone."
    ) in flat


MARKS = '$$("#portdeck-catalog tbody tr").map((r) => r.getAttribute("data-remove-row"))'
CELL_TEXTS = "row0().cells.map((c) => c.textContent)"


def test_confirmation_opens_in_a_full_width_row_under_the_service_row(tmp_path, kubectl):
    """Fails if the confirmation does not open in its own row directly under its service row, with
    one cell spanning every column holding the entry, confirm, cancel and answer, or if the service
    row's own cells change."""
    out = _run(tmp_path, _routes(), "const cellsBefore = " + CELL_TEXTS + ";\n" + PRESS_REMOVE + (
        "const td = panel0().children[0];\n"
        "const inRow = (sel) => row0().querySelector(sel) !== null;\n"
        "const inTd = (sel) => td.querySelector(sel) !== null;\n"
        "emit({next: row0().nextElementSibling === panel0(), marks: " + MARKS + ",\n"
        "  children: panel0().children.length, tag: td.tagName,\n"
        '  col: td.getAttribute("data-col"), span: td.getAttribute("colspan"),\n'
        '  heads: String($$("#portdeck-catalog thead th").length),\n'
        "  width: String(row0().cells.length),\n"
        '  inTd: ["pre[data-remove-entry]", "button[data-remove-confirm]",\n'
        '    "button[data-remove-cancel]", "span[data-remove-answer]"].map(inTd),\n'
        '  inRow: ["div[data-remove-panel]", "pre", "button[data-remove-confirm]",\n'
        '    "button[data-remove-cancel]"].map(inRow),\n'
        "  same: JSON.stringify(" + CELL_TEXTS + ") === JSON.stringify(cellsBefore)});\n"
    ))
    result = out["result"]
    assert result["next"] is True
    assert result["marks"] == [None, "demo-orders", None, None]
    assert result["children"] == 1 and result["tag"] == "TD" and result["col"] is None
    assert result["span"] == result["heads"] == result["width"]
    assert result["inTd"] == [True] * 4
    assert result["inRow"] == [False] * 4
    assert result["same"] is True
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_cancel_takes_the_confirmation_row_out(tmp_path, kubectl):
    """Fails if cancel leaves a confirmation row in the table or the rows' texts differ from before
    the remove press."""
    out = _run(tmp_path, _routes(), "const before = rowTexts();\n" + PRESS_REMOVE + PRESS_CANCEL + (
        'emit({open: $$("tr[data-remove-row]").length,\n'
        "  same: JSON.stringify(rowTexts()) === JSON.stringify(before)});\n"
    ))
    assert out["result"] == {"open": 0, "same": True}
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_an_open_confirmation_is_not_counted_and_status_reaches_service_rows(tmp_path, kubectl):
    """Fails if an open confirmation row is counted as a service, the status poll writes into it or
    misses a service row, or the confirmation row's text changes."""
    running = [{"name": "sample-billing", "state": "running", "reason": ""}]
    count = json.dumps(f'span[class="{TAB_COUNT_CLASS}"]')
    out = _run(tmp_path, _routes(**{"GET /status": [[200, []], [200, running]]}), PRESS_REMOVE + (
        "const shown = panel0().textContent;\n"
        "await tick(" + str(CATALOG_EVERY_MS) + ");\n"
        "const billing = catalogRows()\n"
        '  .find((r) => catalogCell(r, "service").textContent === "sample-billing");\n'
        'emit({summary: $("#portdeck-summary").textContent,\n'
        "  count: $(" + count + ").textContent,\n"
        "  title: billing.querySelector('td[data-col=\"forward\"]').getAttribute(\"title\"),\n"
        '  cols: panel0().querySelectorAll("td[data-col]").length,\n'
        '  titled: panel0().querySelectorAll("td[title]").length,\n'
        "  same: panel0().textContent === shown});\n"
    ))
    assert out["result"] == {
        "summary": SUMMARY_SERVICES + "3" + SUMMARY_RUNNING + "1",
        "count": "3",
        "title": "running",
        "cols": 0,
        "titled": 0,
        "same": True,
    }
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_filter_moves_the_confirmation_with_its_service_row(tmp_path, kubectl):
    """Fails if the filter throws on an open confirmation row, or does not hide and show it with
    its service row."""
    shown = (
        "({hidden: panel0().hidden, names: catalogRows().filter((r) => !r.hidden)\n"
        '  .map((r) => catalogCell(r, "service").textContent)})'
    )
    out = _run(tmp_path, _routes(), PRESS_REMOVE + (
        'await typeInto($("#portdeck-filter"), "billing");\n'
        "const billing = " + shown + ";\n"
        'await typeInto($("#portdeck-filter"), "orders");\n'
        "emit({billing, orders: " + shown + "});\n"
    ))
    assert out["errors"] == []
    assert out["result"] == {
        "billing": {"hidden": True, "names": ["sample-billing"]},
        "orders": {"hidden": False, "names": ["demo-orders"]},
    }
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_second_row_opens_its_own_confirmation_row(tmp_path, kubectl):
    """Fails if a second row's remove press does not open its own confirmation row directly under
    it, a repeated press opens another, or confirmation rows are counted as service rows."""
    routes = _routes(**{PREVIEW: [[200, SHOWN], [200, SHOWN]]})
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_REMOVE + (
        "const billing = catalogRows()\n"
        '  .find((r) => catalogCell(r, "service").textContent === "sample-billing");\n'
        'await click(billing.querySelector("button[data-remove]"));\n'
        "emit({marks: " + MARKS + ", rows: catalogRows().length});\n"
    ))
    assert out["result"] == {
        "marks": [None, "demo-orders", None, "sample-billing", None],
        "rows": 3,
    }
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_design_records_the_confirmation_row():
    """Fails if docs/DESIGN.md does not record the full-width confirmation row or that it is never
    a service row."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    flat = " ".join(design.read_text().split())
    assert "a confirmation row then opens directly under that service row" in flat
    assert "The confirmation row is never a service row" in flat


def test_removing_the_last_row_with_the_form_shows_the_find_card(tmp_path, kubectl):
    """Fails if removing the only row on a page serving the add form shows any card but the find
    card, or its button does not open Discovery as a rail-tab click does."""
    routes = {
        "GET /status": [[200, []]],
        f"GET /spec/{SERVICES[0].name}": [[200, DOC]],
        PREVIEW: [[200, SHOWN]],
        APPLY: APPLIED,
    }
    card = json.dumps("#" + EMPTY_CARD_ID)
    buttons = json.dumps("#" + EMPTY_CARD_ID + " button")
    out = _run(tmp_path, routes, PRESS_REMOVE + PRESS_CONFIRM + (
        "const shown = {rows: rowTexts(),\n"
        "  card: $(" + card + ').getAttribute("hidden"),\n'
        "  text: $(" + card + ").textContent,\n"
        "  buttons: $$(" + buttons + ").map((b) => b.textContent)};\n"
        "await click($(" + json.dumps("#" + EMPTY_CARD_BUTTON_ID) + "));\n"
        "const tab = (id) => document.getElementById(id);\n"
        "emit({...shown,\n"
        '  selected: tab("portdeck-tab-discovery").getAttribute("aria-selected"),\n'
        '  panel: tab("portdeck-panel-discovery").getAttribute("hidden")});\n'
    ), services=(SERVICES[0],))
    result = out["result"]
    assert out["errors"] == []
    assert result["rows"] == [] and result["card"] is None
    assert EMPTY_CARD_TITLE in result["text"] and EMPTY_CARD_LINE in result["text"]
    assert EMPTY_MESSAGE not in result["text"]
    assert result["buttons"] == [EMPTY_CARD_BUTTON]
    assert result["selected"] == "true" and result["panel"] is None
    assert out["replaced"][-1] == "#tab=discovery"
    assert kubectl.calls == []
