"""The several-address check section: one check of typed lines, one row per address with a tick,
and one add press for every ticked row. The page runs in Node through page_harness.run_page with
mocked routes; invented names only; kubectl is reached only through the one fake in
tests/conftest.py, and no test resolves a host name or reaches an address."""

import json
from pathlib import Path

from page_harness import SERVICES, page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_CONFIRM_PATH,
    ADD_DONE_MANY,
    ADD_PREVIEW_PATH,
    ADDRESS_ADD_ID,
    ADDRESS_CHECK_PATH,
    ADDRESS_LIST_ADD_LABEL,
    ADDRESS_LIST_EMPTY,
    ADDRESS_LIST_ID,
    ADDRESS_LIST_PHRASES,
    ADDRESS_LIST_REGISTERED,
    ADDRESS_LIST_SECTION,
    ADDRESS_LIST_SKIPPED,
    ADDRESS_RESULT_KEYS,
    CATALOG_BLANK,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    SOURCE_CHOICE_ID,
    WRITE_UNTICKED,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

CHECK = "POST " + ADDRESS_CHECK_PATH
PREVIEW = "POST " + ADD_PREVIEW_PATH
ADD = "POST " + ADD_CONFIRM_PATH
PROOF = "invented-proof"
PREVIEWED = {PREVIEW: [[200, {"entries": [], "proof": PROOF}]]}
LINES = f"#{ADDRESS_LIST_ID}-lines"
ROWS = f"#{ADDRESS_LIST_ID}-rows li"
ANSWER = f"#{ADDRESS_LIST_ID}-answer"
BUTTON = f"#{ADDRESS_LIST_ID}-add"
ENV = f"#{ADDRESS_LIST_ID}-environment"


def _result(**values) -> dict:
    base = dict.fromkeys(ADDRESS_RESULT_KEYS)
    base["registered"] = False
    base.update(values)
    assert list(base) == list(ADDRESS_RESULT_KEYS)
    return base


FOUND = _result(
    address="http://127.0.0.1:18090", state="found", path="/openapi.json", name="demo-ledger"
)
NO_DOC = _result(address="http://127.0.0.1:18091", state="no-document", name="demo-audit")
WEB = _result(address="http://127.0.0.1:18092", state="web-page", name="demo-web")
NOT_HTTP = _result(address="http://127.0.0.1:18093", state="not-http")
TIMED = _result(address="http://127.0.0.1:18094", state="timed-out")
REFUSED = _result(address="http://127.0.0.1:18095", state="refused")
UNTRUSTED = _result(address="https://invented.example:8443", state="untrusted-certificate")
INVALID = _result(state="invalid", reason="address 8: invented reason")
REGISTERED = _result(
    address="http://127.0.0.1:18096", state="found", path="/openapi.json", name="demo-known",
    registered=True,
)
ALL = [FOUND, NO_DOC, WEB, NOT_HTTP, TIMED, REFUSED, UNTRUSTED, INVALID, REGISTERED]
TYPED_ALL = [f"127.0.0.1:{18090 + i}" for i in range(len(ALL))]
TWO = [FOUND, NO_DOC]
TYPED_TWO = ["127.0.0.1:18090", "127.0.0.1:18091"]


def _file(tmp_path: Path) -> Path:
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    return f


def _app(tmp_path: Path):
    f = _file(tmp_path)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    return build_app(SERVICES, settings, services_file=f)


def _check(typed: list[str]) -> str:
    return (
        f"await typeInto($('{LINES}'), {json.dumps(chr(10).join(typed))});\n"
        f"await click($('#{ADDRESS_LIST_ID}-check'));\n"
    )


def _tick(index: int) -> str:
    return (
        f"$$('{ROWS}')[{index}].querySelector('input[data-tick]').checked = true;\n"
        f"await click($$('{ROWS}')[{index}].querySelector('input[data-tick]'));\n"
    )


SHOW = (
    "emit({\n"
    f"  answer: $('{ANSWER}').textContent,\n"
    f"  label: $('{BUTTON}').textContent,\n"
    f"  ticks: $$('{ROWS}').map((li) => li.querySelector('input[data-tick]').checked === true),\n"
    "  rows: rowTexts(),\n"
    f"  disabled: $('{BUTTON}').disabled,\n"
    "});\n"
)


def _run(app, steps: str, routes: dict) -> dict:
    out = run_page(app, routes, steps)
    assert out["errors"] == []
    return out


def _posts(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["method"] == "POST"]


def _bodies(out: dict, path: str) -> list[dict]:
    return [json.loads(c["body"]) for c in _posts(out) if c["path"] == path]


def _children(node: dict) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict)]


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def test_the_section_is_served_after_the_address_form(tmp_path, kubectl):
    """Fails if the list section is missing, misordered or lacks a control, or is served while
    the add form is not."""
    tree = page_tree(served_page(_app(tmp_path)).text)
    sections = [e["attrs"].get("id") for e in _elements(tree) if e["tag"] == "section"]
    assert sections.index(ADDRESS_LIST_ID) == sections.index(ADDRESS_ADD_ID) + 1
    (section,) = [e for e in _elements(tree) if e["attrs"].get("id") == ADDRESS_LIST_ID]
    by_id = {e["attrs"].get("id"): e for e in _elements(section)}
    labels = [e for e in _elements(section) if e["tag"] == "label"]
    assert any(c["tag"] == "textarea" for lb in labels for c in _children(lb))
    assert by_id[f"{ADDRESS_LIST_ID}-lines"]["tag"] == "textarea"
    assert by_id[f"{ADDRESS_LIST_ID}-check"]["tag"] == "button"
    assert by_id[f"{ADDRESS_LIST_ID}-rows"]["tag"] == "ul"
    assert by_id[f"{ADDRESS_LIST_ID}-environment"]["tag"] == "input"
    selects = [e for e in _elements(section) if e["tag"] == "select"]
    assert [s["attrs"]["id"] for s in selects] == [f"{ADDRESS_LIST_ID}-access"]
    assert _text(by_id[f"{ADDRESS_LIST_ID}-add"]) == "Add 0 ticked addresses"
    assert by_id[f"{ADDRESS_LIST_ID}-answer"]["attrs"]["role"] == "status"
    off = build_app(SERVICES, Settings(port=9123, registry_path=Path("/nonexistent")))
    assert ADDRESS_LIST_SECTION not in served_page(off).text
    assert kubectl.calls == []


def test_one_check_sends_the_non_blank_trimmed_lines(tmp_path, kubectl):
    """Fails if the check is not exactly one POST of the trimmed non-blank lines."""
    steps = (
        f"await typeInto($('{LINES}'), "
        + json.dumps("127.0.0.1:18090\n\n   \n  invented.example:8443  \n18091")
        + ");\n"
        f"await click($('#{ADDRESS_LIST_ID}-check'));\n"
    )
    routes = {CHECK: [[200, {"results": [FOUND, UNTRUSTED, NO_DOC]}]]}
    out = _run(_app(tmp_path), steps, routes)
    posts = _posts(out)
    assert [c["path"] for c in posts] == [ADDRESS_CHECK_PATH]
    assert json.loads(posts[0]["body"]) == {
        "addresses": ["127.0.0.1:18090", "invented.example:8443", "18091"]
    }
    assert kubectl.calls == []


def test_an_empty_box_sends_nothing(tmp_path, kubectl):
    """Fails if an empty or blank box sends a request or answers other than the empty line."""
    for text in ("", "  \n \n"):
        steps = (
            f"await typeInto($('{LINES}'), {json.dumps(text)});\n"
            f"await click($('#{ADDRESS_LIST_ID}-check'));\n" + SHOW
        )
        out = _run(_app(tmp_path), steps, {})
        assert _posts(out) == []
        assert out["result"]["answer"] == ADDRESS_LIST_EMPTY
    assert kubectl.calls == []


def test_each_result_is_one_row_in_words(tmp_path, kubectl):
    """Fails if a row is missing, misordered, or shows the address, name or result otherwise,
    or if markup in an answer is rendered rather than shown as text."""
    results = [*ALL[:-1], REGISTERED]
    results[0] = FOUND | {"name": "<b>x</b>"}
    results[7] = INVALID | {"reason": "<i>y</i>"}
    steps = _check(TYPED_ALL) + (
        f"emit({{ rows: $$('{ROWS}').map((li) => [li.dataset.state,\n"
        "  li.querySelector('span[data-part=\"address\"]').textContent,\n"
        "  li.querySelector('input[data-part=\"name\"]').value,\n"
        "  li.querySelector('span[data-part=\"result\"]').textContent]),\n"
        f"  bold: $$('#{ADDRESS_LIST_ID} b').length, italic: $$('#{ADDRESS_LIST_ID} i').length,\n"
        f"  answer: $('{ANSWER}').textContent }});\n"
    )
    out = _run(_app(tmp_path), steps, {CHECK: [[200, {"results": results}]]})
    rows = out["result"]["rows"]
    p = ADDRESS_LIST_PHRASES
    assert rows == [
        ["found", FOUND["address"], "<b>x</b>", p["found"] + " /openapi.json"],
        ["no-document", NO_DOC["address"], "demo-audit", p["no-document"]],
        ["web-page", WEB["address"], "demo-web", p["web-page"]],
        ["not-http", NOT_HTTP["address"], "", p["not-http"]],
        ["timed-out", TIMED["address"], "", p["timed-out"]],
        ["refused", REFUSED["address"], "", p["refused"]],
        ["untrusted-certificate", UNTRUSTED["address"], "", "Certificate is not trusted"],
        ["invalid", TYPED_ALL[7], "", "Not a valid address: <i>y</i>"],
        ["found", REGISTERED["address"], "demo-known", ADDRESS_LIST_REGISTERED],
    ]
    assert out["result"]["bold"] == 0
    assert out["result"]["italic"] == 0
    assert out["result"]["answer"] == ""
    assert kubectl.calls == []


def test_only_addable_unregistered_rows_can_be_ticked(tmp_path, kubectl):
    """Fails if a tick or name is enabled for any row but found, no-document or web-page not
    already added."""
    steps = _check(TYPED_ALL) + (
        f"emit($$('{ROWS}').map((li) => [li.querySelector('input[data-tick]').disabled,\n"
        "  li.querySelector('input[data-part=\"name\"]').disabled]));\n"
    )
    out = _run(_app(tmp_path), steps, {CHECK: [[200, {"results": ALL}]]})
    enabled = [True, True, True, False, False, False, False, False, False]
    assert out["result"] == [[not e, not e] for e in enabled]
    assert kubectl.calls == []


def test_a_refused_check_shows_its_line_and_no_rows(tmp_path, kubectl):
    """Fails if a refused check shows rows or answers other than the first refused line."""
    steps = _check(TYPED_TWO) + SHOW
    routes = {CHECK: [[422, "refused: invented reason\nmore"]]}
    out = _run(_app(tmp_path), steps, routes)
    assert out["result"]["answer"] == "refused: invented reason"
    assert out["result"]["ticks"] == []
    assert kubectl.calls == []


def test_the_add_label_counts_the_ticks(tmp_path, kubectl):
    """Fails if the add label does not follow the number of ticked rows."""
    label = f"$('{BUTTON}').textContent"
    steps = (
        f"const labels = [{label}];\n"
        + _check(TYPED_ALL[:3])
        + _tick(0)
        + _tick(2)
        + f"labels.push({label});\n"
        + f"$$('{ROWS}')[0].querySelector('input[data-tick]').checked = false;\n"
        + f"await click($$('{ROWS}')[0].querySelector('input[data-tick]'));\n"
        + f"labels.push({label});\n"
        + "emit(labels);\n"
    )
    out = _run(_app(tmp_path), steps, {CHECK: [[200, {"results": ALL[:3]}]]})
    assert out["result"] == [ADDRESS_LIST_ADD_LABEL.replace("{n}", str(n)) for n in (0, 2, 1)]
    assert kubectl.calls == []


def test_the_add_button_is_disabled_while_no_row_is_ticked(tmp_path, kubectl):
    """Fails if the add button is enabled with no row ticked, at first render, after a check or
    after the last tick is cleared, or stays disabled once a row is ticked."""
    state = f"$('{BUTTON}').disabled"
    steps = (
        f"const states = [{state}];\n"
        + _check(TYPED_ALL[:3])
        + f"states.push({state});\n"
        + _tick(0)
        + f"states.push({state});\n"
        + f"$$('{ROWS}')[0].querySelector('input[data-tick]').checked = false;\n"
        + f"await click($$('{ROWS}')[0].querySelector('input[data-tick]'));\n"
        + f"states.push({state});\n"
        + "emit(states);\n"
    )
    out = _run(_app(tmp_path), steps, {CHECK: [[200, {"results": ALL[:3]}]]})
    assert out["result"] == [True, True, False, True]
    assert kubectl.calls == []


def _press(extra: str = "", env: str = "dev") -> str:
    return (
        _check(TYPED_TWO)
        + f"$$('{ROWS}')[0].querySelector('input[data-part=\"name\"]').value = 'demo-edited';\n"
        + _tick(0)
        + _tick(1)
        + f"await typeInto($('{ENV}'), {json.dumps(env)});\n"
        + extra
        + f"await click($('{BUTTON}'));\n"
        + SHOW
    )


EDITED = {
    "name": "demo-edited",
    "address": FOUND["address"],
    "environment": "dev",
    "openapiPath": "/openapi.json",
}
SECOND = {"name": "demo-audit", "address": NO_DOC["address"], "environment": "dev"}


def test_one_press_previews_then_adds_the_ticked_rows(tmp_path, kubectl):
    """Fails if the press is not one preview and then one add of the ticked rows' entries with
    the preview's proof, or carries confirmWrite while read-only."""
    routes = {
        CHECK: [[200, {"results": TWO}]],
        **PREVIEWED,
        ADD: [[200, ADD_DONE_MANY + "demo-edited, demo-audit"]],
    }
    out = _run(_app(tmp_path), _press(), routes)
    assert [c["path"] for c in _posts(out)] == [
        ADDRESS_CHECK_PATH, ADD_PREVIEW_PATH, ADD_CONFIRM_PATH
    ]
    entries = [EDITED, SECOND]
    assert _bodies(out, ADD_PREVIEW_PATH) == [{"entries": entries}]
    assert _bodies(out, ADD_CONFIRM_PATH) == [{"entries": entries, "proof": PROOF}]
    assert kubectl.calls == []


def test_read_write_needs_the_box_and_marks_each_entry(tmp_path, kubectl):
    """Fails if read-write without the write box sends anything, or with it the entries lack
    readOnly false or the bodies lack confirmWrite."""
    access = f"await choose($('#{ADDRESS_LIST_ID}-access'), 'read-write');\n"
    routes = {
        CHECK: [[200, {"results": TWO}]],
        **PREVIEWED,
        ADD: [[200, ADD_DONE_MANY + "demo-edited, demo-audit"]],
    }
    out = _run(_app(tmp_path), _press(access), routes)
    assert [c["path"] for c in _posts(out)] == [ADDRESS_CHECK_PATH]
    assert out["result"]["answer"] == WRITE_UNTICKED
    box = f"$('#{ADDRESS_LIST_ID}-write').checked = true;\n"
    out = _run(_app(tmp_path), _press(access + box), routes)
    entries = [EDITED | {"readOnly": False}, SECOND | {"readOnly": False}]
    assert _bodies(out, ADD_PREVIEW_PATH) == [{"entries": entries, "confirmWrite": True}]
    assert _bodies(out, ADD_CONFIRM_PATH) == [
        {"entries": entries, "confirmWrite": True, "proof": PROOF}
    ]
    assert kubectl.calls == []


def test_a_successful_add_marks_new_rows_and_clears_the_ticks(tmp_path, kubectl):
    """Fails if an added address lacks its services row and mark, a tick stays, or the label or
    answer is otherwise."""
    line = ADD_DONE_MANY + "demo-edited, demo-audit"
    routes = {CHECK: [[200, {"results": TWO}]], **PREVIEWED, ADD: [[200, line]]}
    steps = _press().replace("emit({\n", "emit({\n  ns: [cellText(2, 'namespace'), "
        "cellText(3, 'namespace')],\n  names: [cellText(2, 'service'), cellText(3, 'service')],\n"
        "  marks: [partText(2, 'forward', 'added'), partText(3, 'forward', 'added')],\n", 1)
    out = _run(_app(tmp_path), steps, routes)
    result = out["result"]
    assert result["ns"] == ["127.0.0.1:18090", "127.0.0.1:18091"]
    assert result["names"] == ["demo-edited", "demo-audit"]
    assert result["marks"] == [PRESS_ADDED_MARK, PRESS_ADDED_MARK]
    assert result["answer"] == line
    assert result["ticks"] == [False, False]
    assert result["label"] == ADDRESS_LIST_ADD_LABEL.replace("{n}", "0")
    assert result["disabled"] is True
    assert len(result["rows"]) == len(SERVICES) + 2
    assert kubectl.calls == []


def test_a_name_served_from_the_next_start_gets_no_row(tmp_path, kubectl):
    """Fails if a name the add answer serves from the next start gains a services row."""
    line = ADD_DONE_MANY + "demo-edited, demo-audit" + ADDRESS_LIST_SKIPPED + "demo-audit"
    routes = {CHECK: [[200, {"results": TWO}]], **PREVIEWED, ADD: [[200, line]]}
    out = _run(_app(tmp_path), _press(), routes)
    rows = out["result"]["rows"]
    assert len(rows) == len(SERVICES) + 1
    assert rows[-1][1] == "demo-edited"
    assert out["result"]["answer"] == line
    assert kubectl.calls == []


def test_a_refusal_keeps_the_ticks_and_writes_nothing(tmp_path, kubectl):
    """Fails if a refused preview sends an add, a refused add adds a row, a refusal clears a
    tick, or nothing ticked or no environment sends a request."""
    base = {CHECK: [[200, {"results": TWO}]]}
    out = _run(_app(tmp_path), _press(), base | {PREVIEW: [[422, "refused: one\ntwo"]]})
    assert [c["path"] for c in _posts(out)] == [ADDRESS_CHECK_PATH, ADD_PREVIEW_PATH]
    assert out["result"]["answer"] == "refused: one"
    assert out["result"]["ticks"] == [True, True]
    assert out["result"]["disabled"] is False
    routes = base | PREVIEWED | {ADD: [[409, "refused: changed\nmore"]]}
    out = _run(_app(tmp_path), _press(), routes)
    assert [c["path"] for c in _posts(out)][-1] == ADD_CONFIRM_PATH
    assert out["result"]["answer"] == "refused: changed"
    assert out["result"]["ticks"] == [True, True]
    assert len(out["result"]["rows"]) == len(SERVICES)
    none = _check(TYPED_TWO) + f"await typeInto($('{ENV}'), 'dev');\n" + (
        f"await click($('{BUTTON}'));\n" + SHOW
    )
    out = _run(_app(tmp_path), none, base)
    assert [c["path"] for c in _posts(out)] == [ADDRESS_CHECK_PATH]
    assert out["result"]["answer"] == ""
    assert out["result"]["disabled"] is True
    out = _run(_app(tmp_path), _press(env=""), base)
    assert [c["path"] for c in _posts(out)] == [ADDRESS_CHECK_PATH]
    assert out["result"]["answer"] == "missing required field: environment"
    assert out["result"]["ticks"] == [True, True]
    assert kubectl.calls == []


def test_the_source_choice_hides_and_shows_the_section(tmp_path, kubectl):
    """Fails if choosing Kubernetes cluster leaves the list shown or Address (URL) hides it."""
    hidden = f"document.getElementById('{ADDRESS_LIST_ID}').getAttribute('hidden') !== null"
    steps = (
        f"await choose($('#{SOURCE_CHOICE_ID}'), 'kubernetes');\n"
        f"const k = {hidden};\n"
        f"await choose($('#{SOURCE_CHOICE_ID}'), 'address');\n"
        f"emit([k, {hidden}]);\n"
    )
    out = _run(_app(tmp_path), steps, {})
    assert out["result"] == [True, False]
    assert kubectl.calls == []


def test_the_entries_shape_is_written_by_the_real_routes(tmp_path, kubectl):
    """Fails if the page's entries shape is not accepted by the real preview and add routes and
    appended to the services file in one write naming both."""
    f = _file(tmp_path)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    app = build_app(SERVICES, settings, services_file=f)
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    body = {"entries": [EDITED, SECOND]}
    before = f.read_bytes()
    shown = client.post(ADD_PREVIEW_PATH, json=body, headers=headers)
    assert shown.status_code == 200, shown.text
    added = client.post(
        ADD_CONFIRM_PATH, json=body | {"proof": shown.json()["proof"]}, headers=headers
    )
    assert added.status_code == 200, added.text
    assert added.text == ADD_DONE_MANY + "demo-edited, demo-audit"
    texts = [p["entry"] for p in shown.json()["entries"]]
    assert f.read_bytes() == before + "".join(texts).encode("utf-8")
    loaded = {s.name: s for s in load_registry(f)}
    assert loaded["demo-edited"].openapi_path == "/openapi.json"
    assert loaded["demo-audit"].address == NO_DOC["address"]
    assert kubectl.calls == []



def test_an_address_added_row_asks_for_no_reload(tmp_path, kubectl):
    """Fails if an address-added row asks for a reload."""
    line = ADD_DONE_MANY + "demo-edited, demo-audit"
    routes = {CHECK: [[200, {"results": TWO}]], **PREVIEWED, ADD: [[200, line]]}
    steps = _press().replace(
        "emit({\n",
        "emit({\n  forwards: [cellText(2, 'forward'), cellText(3, 'forward')],\n",
        1,
    )
    app = _app(tmp_path)
    out = _run(app, steps, routes)
    assert out["result"]["forwards"] == [PRESS_ADDED_MARK + PRESS_ADDED_JOIN + CATALOG_BLANK] * 2
    assert "reload to see" not in served_page(app).text
    assert kubectl.calls == []


def test_the_design_names_the_added_address_row():
    """Fails if docs/DESIGN.md still asks for a reload or says an address row does not join."""
    flat = " ".join(
        (Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md").read_text().split()
    )
    assert "reload to see whether it answers" not in flat
    assert "in its forward cell `added just now`, before its live state" in flat
    assert "A row added for an address joins through `joinRow` too" in flat
    assert "does not join" not in flat
