"""The access choice on the by-hand form, the address form and the add-selected section, run
through tests/page_harness.py; kubectl is reached only through the one fake in tests/conftest.py.
Invented names only."""

import contextlib
import json
from pathlib import Path

import pytest
from page_harness import page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE,
    ONE_PRESS_PATH,
    READ_ONLY_MARK,
    SERVICES_READ_HEADER,
    SOURCE_CHOICE_ID,
    WRITE_CONFIRM_LABEL,
    WRITE_METHODS,
    WRITE_UNTICKED,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
FORMS = {
    "kubernetes": (
        "portdeck-add",
        {
            "name": "invented-new",
            "context": "invented-ctx-east",
            "namespace": "demo",
            "target": "svc/invented-new",
            "remotePort": 8080,
            "localPort": 18090,
            "openapiPath": "/openapi.json",
            "environment": "dev",
        },
    ),
    "address": (
        "portdeck-add-address",
        {"name": "demo-ledger", "address": "http://127.0.0.1:18090", "environment": "dev"},
    ),
}
PREVIEW = {"POST /services/preview": [[200, {"entry": "invented entry text", "proof": "invented-proof"}]]}
MARKED = "dev " + READ_ONLY_MARK

CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
CONTEXT = "invented-ctx-west"
LISTED = "/discovery/services?" + f"context={CONTEXT}&namespace=demo"
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{CONTEXT}"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
ROWS = [
    {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": True},
    {"name": "invented-a", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-b", "readiness": "ready", "reason": None, "registered": False},
]
DIGEST = "invented-digest"
LISTING_ROUTE = {"GET " + LISTED: [[200, ROWS, {SERVICES_READ_HEADER: DIGEST}]]}
LIST = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
ENV = '$("#portdeck-batch-environment").value = "dev";\n'
PRESS = 'await click($("#portdeck-batch-press"));\n'


def _box(row: int) -> str:
    return f'$$("#portdeck-listing-rows tr")[{row}].querySelector("input[data-select]")'


def _tick(row: int) -> str:
    return f"{_box(row)}.checked = true;\nawait click({_box(row)});\n"


def _result(name: str) -> dict:
    return {
        "context": CONTEXT, "namespace": "demo", "service": name, "state": "found",
        "outcome": "found", "name": name, "reason": None,
    }


def _answer(*names: str) -> dict:
    return {
        "results": [_result(n) for n in names], "renames": [], "written": True,
        "needs": None, "next_start": [],
    }


def _app(tmp_path: Path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    return build_app((), settings, services_file=f)


def _batch_app(tmp_path: Path, add: bool = True):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    settings = Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=CONTEXTS,
        page_discovery=True,
        page_add_service=add,
    )
    return build_app(
        (),
        settings,
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )


def _run(app, routes: dict, steps: str) -> dict:
    out = run_page(app, routes, steps)
    assert out["errors"] == []
    assert out["unrouted"] == []
    return out


def _fill(prefix: str, entry: dict) -> str:
    return (
        "const entry = " + json.dumps(entry) + ";\n"
        f"$$('#{prefix} input[data-field]').forEach((input) => {{"
        " input.value = String(entry[input.dataset.field] ?? ''); });\n"
    )


def _access(prefix: str, value: str) -> str:
    return f"await choose($('#{prefix}-access'), {json.dumps(value)});\n"


def _tick_write(prefix: str, on: bool = True) -> str:
    return f"$('#{prefix}-write').checked = {'true' if on else 'false'};\n"


def _preview(prefix: str) -> str:
    return f"await click($('#{prefix}-preview'));\n"


def _confirm(prefix: str) -> str:
    return f"await click($('#{prefix}-confirm'));\n"


def _posts(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["method"] == "POST"]


def _presses(out: dict) -> list[dict]:
    return [c for c in _posts(out) if c["path"] == ONE_PRESS_PATH]


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _by_id(tree: dict, id_: str) -> dict:
    found = [e for e in _elements(tree) if e["attrs"].get("id") == id_]
    assert len(found) == 1, id_
    return found[0]


SECTION_PAGES = {"portdeck-add": False, "portdeck-add-address": False, "portdeck-batch": True}


def _section_app(tmp_path: Path, prefix: str):
    return _batch_app(tmp_path) if SECTION_PAGES[prefix] else _app(tmp_path)


@pytest.mark.parametrize("prefix", list(SECTION_PAGES))
def test_each_section_has_one_access_choice_read_only_first_and_selected(tmp_path, prefix):
    """Fails if a section lacks exactly one access choice, or it does not offer read-only first
    and selected, then read-write."""
    tree = page_tree(served_page(_section_app(tmp_path, prefix)).text)
    section = _by_id(tree, prefix)
    selects = [
        e for e in _elements(section)
        if e["tag"] == "select" and "data-field" not in e["attrs"]
    ]
    assert len(selects) == 1
    assert selects[0]["attrs"]["id"] == prefix + "-access"
    options = [e for e in _elements(selects[0]) if e["tag"] == "option"]
    assert [(o["attrs"]["value"], _text(o)) for o in options] == [
        ("read-only", "read-only"), ("read-write", "read-write"),
    ]
    assert "selected" in options[0]["attrs"]
    assert "selected" not in options[1]["attrs"]


@pytest.mark.parametrize("prefix", list(SECTION_PAGES))
def test_the_box_is_hidden_until_read_write(tmp_path, prefix):
    """Fails if the write-method box shows before read-write is chosen or stays after
    read-only is chosen again."""
    hidden = f"$('#{prefix}-write-line').getAttribute('hidden') !== null"
    steps = (
        f"const atLoad = {hidden};\n"
        + _access(prefix, "read-write")
        + f"const writing = {hidden};\n"
        + _access(prefix, "read-only")
        + f"emit({{ atLoad, writing, back: {hidden} }});\n"
    )
    out = _run(_section_app(tmp_path, prefix), {}, steps)
    assert out["result"] == {"atLoad": True, "writing": False, "back": True}


@pytest.mark.parametrize("prefix", list(SECTION_PAGES))
def test_the_box_label_names_the_write_methods(tmp_path, prefix):
    """Fails if the write-method box's label does not name every write method."""
    tree = page_tree(served_page(_section_app(tmp_path, prefix)).text)
    line = _by_id(tree, prefix + "-write-line")
    labels = [e for e in _elements(line) if e["tag"] == "label"]
    assert len(labels) == 1
    assert _text(labels[0]).strip() == "allow write methods: POST, PUT, PATCH, DELETE"
    assert _text(labels[0]).strip() == WRITE_CONFIRM_LABEL
    assert WRITE_METHODS == ("POST", "PUT", "PATCH", "DELETE")


@pytest.mark.parametrize("form", list(FORMS))
def test_read_only_sends_todays_request(tmp_path, form, kubectl):
    """Fails if a read-only preview or add carries any access key."""
    prefix, entry = FORMS[form]
    routes = {**PREVIEW, "POST /services/add": [[200, ADD_DONE + entry["name"]]]}
    out = _run(_app(tmp_path), routes, _fill(prefix, entry) + _preview(prefix) + _confirm(prefix))
    preview, add = _posts(out)
    assert json.loads(preview["body"]) == {"entry": entry}
    assert json.loads(add["body"]) == {"entry": entry, "proof": "invented-proof"}
    assert kubectl.calls == []


@pytest.mark.parametrize("form", list(FORMS))
def test_read_write_unticked_preview_sends_nothing(tmp_path, form):
    """Fails if a read-write preview with the box unticked sends anything or stays silent."""
    prefix, entry = FORMS[form]
    steps = (
        _fill(prefix, entry) + _access(prefix, "read-write") + _preview(prefix)
        + f"emit($('#{prefix}-answer').textContent);\n"
    )
    out = _run(_app(tmp_path), PREVIEW, steps)
    assert _posts(out) == []
    assert out["result"] == WRITE_UNTICKED


@pytest.mark.parametrize("form", list(FORMS))
def test_read_write_unticked_add_sends_nothing(tmp_path, form):
    """Fails if an add pressed after the box was unticked sends the add."""
    prefix, entry = FORMS[form]
    steps = (
        _fill(prefix, entry) + _access(prefix, "read-write") + _tick_write(prefix)
        + _preview(prefix) + _tick_write(prefix, False) + _confirm(prefix)
        + f"emit($('#{prefix}-answer').textContent);\n"
    )
    out = _run(_app(tmp_path), PREVIEW, steps)
    assert [c["path"] for c in _posts(out)] == ["/services/preview"]
    assert out["result"] == WRITE_UNTICKED


@pytest.mark.parametrize("form", list(FORMS))
def test_read_write_ticked_sends_access_and_confirmation(tmp_path, form):
    """Fails if a ticked read-write preview or add does not carry readOnly false and
    confirmWrite true."""
    prefix, entry = FORMS[form]
    routes = {**PREVIEW, "POST /services/add": [[200, ADD_DONE + entry["name"]]]}
    steps = (
        _fill(prefix, entry) + _access(prefix, "read-write") + _tick_write(prefix)
        + _preview(prefix) + _confirm(prefix)
    )
    out = _run(_app(tmp_path), routes, steps)
    preview, add = _posts(out)
    sent = {"entry": {**entry, "readOnly": False}, "confirmWrite": True}
    assert json.loads(preview["body"]) == sent
    assert json.loads(add["body"]) == {**sent, "proof": "invented-proof"}


@pytest.mark.parametrize("form", list(FORMS))
def test_the_real_routes_accept_the_sent_read_write_body(tmp_path, form, kubectl):
    """Fails if the real preview or add route refuses the read-write body the page sends."""
    prefix, entry = FORMS[form]
    app = _app(tmp_path)
    steps = (
        _fill(prefix, entry) + _access(prefix, "read-write") + _tick_write(prefix)
        + _preview(prefix)
    )
    (sent,) = _posts(_run(app, PREVIEW, steps))
    body = json.loads(sent["body"])
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    shown = client.post("/services/preview", headers=headers, json=body)
    assert shown.status_code == 200, shown.text
    assert "readOnly = false\n" in shown.json()["entry"]
    added = client.post(
        "/services/add", headers=headers, json={**body, "proof": shown.json()["proof"]}
    )
    assert added.status_code == 200, added.text
    assert added.text == ADD_DONE + entry["name"]
    assert kubectl.calls == []


@pytest.mark.parametrize("form", list(FORMS))
def test_any_field_change_unticks_the_box(tmp_path, form):
    """Fails if a field edit or an access change leaves the write-method box ticked."""
    prefix, entry = FORMS[form]
    checked = f"$('#{prefix}-write').checked === true"
    steps = (
        _fill(prefix, entry) + _access(prefix, "read-write") + _tick_write(prefix)
        + f"await typeInto($('#{prefix} input[data-field=\"name\"]'), 'invented-other');\n"
        + f"const typed = {checked};\n"
        + _tick_write(prefix) + _access(prefix, "read-only")
        + f"emit({{ typed, chosen: {checked} }});\n"
    )
    out = _run(_app(tmp_path), {}, steps)
    assert out["result"] == {"typed": False, "chosen": False}


def test_switching_the_source_unticks_every_box(tmp_path):
    """Fails if switching the source leaves either form's write-method box ticked."""
    prefixes = [prefix for prefix, _ in FORMS.values()]
    steps = (
        "".join(_access(p, "read-write") + _tick_write(p) for p in prefixes)
        + f"await choose($('#{SOURCE_CHOICE_ID}'), 'kubernetes');\n"
        + "emit(["
        + ", ".join(f"$('#{p}-write').checked === true" for p in prefixes)
        + "]);\n"
    )
    out = _run(_app(tmp_path), {}, steps)
    assert out["result"] == [False, False]


@pytest.mark.parametrize("access", ["read-only", "read-write"])
@pytest.mark.parametrize("form", list(FORMS))
def test_added_row_marks_read_only_only_when_read_only(tmp_path, form, access):
    """Fails if an added row lacks the read-only mark when read-only was chosen, or carries it
    when read-write was."""
    prefix, entry = FORMS[form]
    routes = {**PREVIEW, "POST /services/add": [[200, ADD_DONE + entry["name"]]]}
    choice = _access(prefix, "read-write") + _tick_write(prefix) if access == "read-write" else ""
    steps = (
        _fill(prefix, entry) + choice + _preview(prefix) + _confirm(prefix)
        + "emit(cellText(rowTexts().length - 1, 'environment'));\n"
    )
    out = _run(_app(tmp_path), routes, steps)
    assert out["result"] == (MARKED if access == "read-only" else "dev")


def _batch_routes(*names: str) -> dict:
    return LISTING_ROUTE | {"POST " + ONE_PRESS_PATH: [[200, _answer(*names)]]}


def _selected(*names: str) -> list[dict]:
    return [{"context": CONTEXT, "namespace": "demo", "service": n} for n in names]


def test_batch_read_only_press_sends_no_access(tmp_path, kubectl):
    """Fails if a read-only add-selected press carries any access key."""
    out = _run(_batch_app(tmp_path), _batch_routes("invented-a"), LIST + _tick(1) + ENV + PRESS)
    (call,) = _presses(out)
    assert json.loads(call["body"]) == {
        "selected": _selected("invented-a"), "environment": "dev", "read": DIGEST,
    }
    assert kubectl.calls == []


def test_batch_read_write_unticked_sends_nothing(tmp_path):
    """Fails if a read-write add-selected press with the box unticked sends anything."""
    steps = (
        LIST + _tick(1) + ENV + _access("portdeck-batch", "read-write") + PRESS
        + 'emit($("#portdeck-batch-answer").textContent);\n'
    )
    out = _run(_batch_app(tmp_path), _batch_routes("invented-a"), steps)
    assert _presses(out) == []
    assert out["result"] == WRITE_UNTICKED


def test_batch_read_write_ticked_sends_access_and_confirmation(tmp_path):
    """Fails if a ticked read-write press does not set readOnly false on every selected row
    and confirmWrite true once."""
    steps = (
        LIST + _tick(1) + ENV + _access("portdeck-batch", "read-write")
        + _tick_write("portdeck-batch") + PRESS
    )
    out = _run(_batch_app(tmp_path), _batch_routes("invented-a"), steps)
    (call,) = _presses(out)
    assert json.loads(call["body"]) == {
        "selected": [{**s, "readOnly": False} for s in _selected("invented-a")],
        "environment": "dev",
        "read": DIGEST,
        "confirmWrite": True,
    }


def test_batch_row_or_field_change_unticks_the_box(tmp_path):
    """Fails if a row tick, an environment edit or select-all leaves the box ticked."""
    checked = "$('#portdeck-batch-write').checked === true"
    steps = (
        LIST + _tick(1) + _access("portdeck-batch", "read-write")
        + _tick_write("portdeck-batch") + _tick(2) + f"const row = {checked};\n"
        + _tick_write("portdeck-batch")
        + "await typeInto($('#portdeck-batch-environment'), 'dev');\n"
        + f"const field = {checked};\n"
        + _tick_write("portdeck-batch")
        + "await click($('#portdeck-listing-select-all'));\n"
        + f"emit({{ row, field, all: {checked} }});\n"
    )
    out = _run(_batch_app(tmp_path), LISTING_ROUTE, steps)
    assert out["result"] == {"row": False, "field": False, "all": False}


@pytest.mark.parametrize("access", ["read-only", "read-write"])
def test_batch_rows_carry_the_mark_only_when_read_only(tmp_path, access):
    """Fails if added rows lack the mark after a read-only press or carry it after read-write."""
    choice = (
        _access("portdeck-batch", "read-write") + _tick_write("portdeck-batch")
        if access == "read-write"
        else ""
    )
    steps = (
        LIST + _tick(1) + _tick(2) + ENV + choice + PRESS
        + "emit(rowTexts().map((r) => r[2]));\n"
    )
    out = _run(_batch_app(tmp_path), _batch_routes("invented-a", "invented-b"), steps)
    want = MARKED if access == "read-only" else "dev"
    assert out["result"] == [want, want]


def test_check_mode_has_no_access_choice(tmp_path):
    """Fails if the check-only add-selected section offers an access choice."""
    page = served_page(_batch_app(tmp_path, add=False)).text
    assert "portdeck-batch-access" not in page
    assert "portdeck-batch-write" not in page


def test_the_design_describes_the_access_choice():
    """Fails if docs/DESIGN.md does not describe the access choice and its refusal line."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert (
        "each carry one access choice, `read-only` first and selected, then `read-write`" in flat
    )
    assert "read-write needs the write-methods box ticked; nothing was sent" in flat
