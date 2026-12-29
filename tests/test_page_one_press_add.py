"""The listing's one-press add, run in Node: a checkbox per unregistered listed row and one button
that sends POST /discovery/add for the ticked rows. Its answers are mocked with the shapes the
route returns; tests/test_one_press_add.py is the route's own oracle. kubectl is reached only
through the one fake in tests/conftest.py. Invented names only."""

import contextlib
import json
from pathlib import Path

import pytest
from page_harness import SERVICES, run_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE_MANY,
    ADD_MISSING_ONE,
    BATCH_OPEN_LABEL,
    CATALOG_BLANK,
    DISCOVERY_PATH,
    EDIT_LABEL,
    NARROW_OPEN,
    ONE_PRESS_ADD_SETTING,
    ONE_PRESS_CHANGED,
    ONE_PRESS_PATH,
    ONE_PRESS_PROBE_SETTING,
    PAGE_STYLE,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    PRESS_NEEDS,
    PRESS_PROBING_OFF_LINE,
    PRESS_SCRIPT,
    READ_ONLY_MARK,
    REMOVE_LABEL,
    SERVICES_READ_HEADER,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
CONTEXT = "invented-ctx-west"
QUERY = f"context={CONTEXT}&namespace=demo"
LISTED = DISCOVERY_PATH + "?" + QUERY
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
    {"name": "invented-c", "readiness": "ready", "reason": None, "registered": False},
]
DIGEST = "invented-digest"
LISTING_ROUTE = {"GET " + LISTED: [[200, ROWS, {SERVICES_READ_HEADER: DIGEST}]]}
MARKED = "dev " + READ_ONLY_MARK
LIST = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
ENV = '$("#portdeck-batch-environment").value = "dev";\n'
PRESS = 'await click($("#portdeck-batch-press"));\n'
SHOWN = (
    'emit({answer: $("#portdeck-batch-answer").textContent,\n'
    '  lines: $$("#portdeck-batch-results li").map((li) => li.textContent),\n'
    "  rows: rowTexts().map((r) => r.slice(0, 3)),\n"
    '  hidden: $("#portdeck-batch-press").getAttribute("hidden") !== null,\n'
    '  ticked: $$("#portdeck-listing-rows input[data-select]").filter((b) => b.checked === true)'
    ".length});\n"
)


def _box(row: int) -> str:
    return f'$$("#portdeck-listing-rows tr")[{row}].querySelector("input[data-select]")'


def _tick(row: int, on: bool = True) -> str:
    return f"{_box(row)}.checked = {'true' if on else 'false'};\nawait click({_box(row)});\n"


def _selected(*names: str) -> list[dict]:
    return [{"context": CONTEXT, "namespace": "demo", "service": n} for n in names]


def _result(name: str, outcome: str, chosen: str | None, reason: str | None = None) -> dict:
    state = {"found": "found", "no-document": "no-document", "not-added": "refused"}[outcome]
    return {
        "context": CONTEXT, "namespace": "demo", "service": name, "state": state,
        "outcome": outcome, "name": chosen, "reason": reason,
    }


def _answer(results, renames=(), written=True, needs=None, next_start=()) -> dict:
    return {
        "results": list(results), "renames": list(renames), "written": written,
        "needs": needs, "next_start": list(next_start),
    }


def _settings(services: Path, **changes) -> Settings:
    options = {
        "port": 9123,
        "registry_path": services,
        "discovery_contexts": CONTEXTS,
        "page_discovery": True,
        "page_add_service": True,
    } | changes
    return Settings(**options)


def _app(tmp_path, **changes):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    app = build_app(
        (),
        _settings(services, **changes),
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )
    return app, services


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _presses(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["method"] == "POST" and c["path"] == ONE_PRESS_PATH]


def _routes(*answers) -> dict:
    return LISTING_ROUTE | {"POST " + ONE_PRESS_PATH: list(answers)}


def _clean(out: dict, kubectl) -> None:
    assert out["unrouted"] == []
    assert kubectl.calls == []


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the page each one serves."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_ADD_SERVICE", raising=False)
    monkeypatch.delenv("PORTDECK_DISCOVERY_CONTEXTS", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_DISCOVERY", raising=False)
    monkeypatch.delenv("PORTDECK_UP_DEFER_FORWARD", raising=False)
    pages = []

    def runner(app, host, port):
        pages.append(_client(app).get("/").text)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    return pages


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_unregistered_rows_get_a_checkbox_and_registered_rows_none(kubectl, tmp_path):
    """Fails if a registered row offers a checkbox or an unregistered row lacks one."""
    app, _ = _app(tmp_path)
    steps = LIST + (
        'emit($$("#portdeck-listing-rows tr").map((r) =>\n'
        '  r.querySelectorAll("input[data-select]").length));\n'
    )
    out = run_page(app, LISTING_ROUTE, steps)
    assert out["result"] == [0, 1, 1, 1]
    _clean(out, kubectl)


def test_the_button_is_hidden_until_a_row_is_ticked_and_counts_the_ticks(kubectl, tmp_path):
    """Fails if the press button shows with nothing ticked or does not name the ticked count."""
    app, _ = _app(tmp_path)
    read = (
        '({hidden: $("#portdeck-batch-press").getAttribute("hidden") !== null,\n'
        '  label: $("#portdeck-batch-press").textContent})'
    )
    steps = (
        LIST
        + f"const before = {read};\n"
        + _tick(1)
        + f"const one = {read};\n"
        + _tick(2)
        + f"const two = {read};\n"
        + _tick(1, False)
        + _tick(2, False)
        + f"emit({{before, one, two, none: {read}}});\n"
    )
    out = run_page(app, LISTING_ROUTE, steps)
    assert out["result"]["before"]["hidden"] is True
    assert out["result"]["one"] == {"hidden": False, "label": "Add 1 selected services"}
    assert out["result"]["two"] == {"hidden": False, "label": "Add 2 selected services"}
    assert out["result"]["none"]["hidden"] is True
    _clean(out, kubectl)


def test_one_press_sends_the_ticked_rows_once_with_environment_and_read(kubectl, tmp_path):
    """Fails if one press sends other than one request naming the ticked rows, the environment
    and the digest the listing was read at, with the page token."""
    app, _ = _app(tmp_path)
    answer = _answer([
        _result("invented-a", "found", "invented-a"),
        _result("invented-c", "no-document", "invented-c"),
    ])
    out = run_page(app, _routes([200, answer]), LIST + _tick(1) + _tick(3) + ENV + PRESS)
    (call,) = _presses(out)
    assert json.loads(call["body"]) == {
        "selected": _selected("invented-a", "invented-c"), "environment": "dev", "read": DIGEST,
    }
    assert call["token"] == out["token"]
    assert call["request"] == "1"
    _clean(out, kubectl)


def test_found_and_no_document_services_appear_as_rows_without_reload(kubectl, tmp_path):
    """Fails if the result lines are not exact, the added services do not join the services
    table in place, or the ticks and the button stay after the write."""
    app, _ = _app(tmp_path)
    answer = _answer([
        _result("invented-a", "found", "invented-a"),
        _result("invented-c", "no-document", "invented-c"),
    ])
    steps = LIST + "const rowsBefore = rowTexts().length;\n" + _tick(1) + _tick(3) + ENV + PRESS
    out = run_page(app, _routes([200, answer]), steps + SHOWN)
    assert out["result"]["lines"] == [
        "invented-a: API document found; added as invented-a",
        "invented-c: no API document; added as invented-c",
    ]
    assert out["result"]["answer"] == ADD_DONE_MANY + "invented-a, invented-c"
    assert out["result"]["rows"] == [
        ["demo", "invented-a", MARKED], ["demo", "invented-c", MARKED],
    ]
    assert [c for c in out["calls"] if c["path"] == "/"] == []
    assert out["result"]["ticked"] == 0
    assert out["result"]["hidden"] is True
    _clean(out, kubectl)


def test_a_service_served_from_the_next_start_is_named_and_gets_no_row(kubectl, tmp_path):
    """Fails if a name joining only at the next start is not named or gains a row now."""
    app, _ = _app(tmp_path)
    answer = _answer(
        [_result("invented-a", "found", "invented-a"), _result("invented-b", "found", "invented-b")],
        next_start=["invented-b"],
    )
    out = run_page(app, _routes([200, answer]), LIST + _tick(1) + _tick(2) + ENV + PRESS + SHOWN)
    assert out["result"]["answer"] == (
        ADD_DONE_MANY + "invented-a, invented-b; served from the next start: invented-b"
    )
    assert out["result"]["rows"] == [["demo", "invented-a", MARKED]]
    _clean(out, kubectl)


def test_a_refused_probe_is_not_added_with_its_reason(kubectl, tmp_path):
    """Fails if a service whose probe was refused is not shown with its reason, or gains a row."""
    app, _ = _app(tmp_path)
    answer = _answer(
        [_result("invented-b", "not-added", None, "Connection refused")], written=False
    )
    out = run_page(app, _routes([200, answer]), LIST + _tick(2) + ENV + PRESS + SHOWN)
    assert out["result"]["lines"] == ["invented-b: not added: Connection refused"]
    assert out["result"]["rows"] == []
    _clean(out, kubectl)


def test_a_clashing_name_is_renamed_and_shown(kubectl, tmp_path):
    """Fails if a renamed service does not name its rename and join under its new name."""
    app, _ = _app(tmp_path)
    answer = _answer(
        [_result("invented-a", "found", "invented-a-demo")],
        renames=[{"from": "invented-a", "to": "invented-a-demo"}],
    )
    out = run_page(app, _routes([200, answer]), LIST + _tick(1) + ENV + PRESS + SHOWN)
    assert out["result"]["lines"] == [
        "invented-a: API document found; added as invented-a-demo",
        "renamed invented-a to invented-a-demo",
    ]
    assert out["result"]["rows"] == [["demo", "invented-a-demo", MARKED]]
    _clean(out, kubectl)


def test_adding_off_checks_writes_nothing_and_names_the_setting(kubectl, tmp_path):
    """Fails if, with adding off, the button does not check, the body carries more than the
    selection, or the answer does not name the adding setting."""
    app, services = _app(tmp_path, page_add_service=False)
    before = services.read_bytes()
    answer = _answer(
        [_result("invented-a", "found", "invented-a")], written=False, needs=ONE_PRESS_ADD_SETTING
    )
    steps = (
        LIST + _tick(1)
        + 'const label = $("#portdeck-batch-press").textContent;\n'
        + 'const environment = $("#portdeck-batch-environment");\n'
        + PRESS
        + "const shown = {answer: $(\"#portdeck-batch-answer\").textContent,\n"
        + '  lines: $$("#portdeck-batch-results li").map((li) => li.textContent),\n'
        + "  rows: rowTexts().length};\n"
        + "emit({label, environment: environment === null, shown});\n"
    )
    out = run_page(app, _routes([200, answer]), steps)
    assert out["result"]["label"] == "Check 1 selected services"
    assert out["result"]["environment"] is True
    (call,) = _presses(out)
    assert json.loads(call["body"]) == {"selected": _selected("invented-a")}
    assert out["result"]["shown"]["answer"] == PRESS_NEEDS.replace(
        "{setting}", ONE_PRESS_ADD_SETTING
    )
    assert out["result"]["shown"]["lines"] == [
        "invented-a: API document found; would be added as invented-a"
    ]
    assert out["result"]["shown"]["rows"] == 0
    assert services.read_bytes() == before
    _clean(out, kubectl)


def test_no_environment_sends_nothing(kubectl, tmp_path):
    """Fails if a press with no environment sends a request or stays silent."""
    app, _ = _app(tmp_path)
    out = run_page(app, _routes([200, _answer([])]), LIST + _tick(1) + PRESS + SHOWN)
    assert out["result"]["answer"] == ADD_MISSING_ONE + "environment"
    assert _presses(out) == []
    _clean(out, kubectl)


def test_a_refusal_shows_its_one_line(kubectl, tmp_path):
    """Fails if a refused press does not show its first line, or adds a row."""
    app, _ = _app(tmp_path)
    line = f"refused: changed: {ONE_PRESS_CHANGED}"
    out = run_page(app, _routes([409, line + "\n"]), LIST + _tick(1) + ENV + PRESS + SHOWN)
    assert out["result"]["answer"] == line
    assert out["result"]["rows"] == []
    assert out["result"]["hidden"] is False
    _clean(out, kubectl)


def test_probing_off_shows_no_checkbox_no_button_and_names_the_setting(kubectl, tmp_path):
    """Fails if, with probing off, the listing offers a checkbox or the press, or does not name
    the probing setting."""
    app, _ = _app(tmp_path, page_discovery=False)
    page = _client(app).get("/").text
    assert PRESS_PROBING_OFF_LINE in page
    assert ONE_PRESS_PROBE_SETTING in PRESS_PROBING_OFF_LINE
    assert 'id="portdeck-batch"' not in page
    assert "portdeck-press-script" not in page
    steps = LIST + 'emit($$("#portdeck-listing-rows input[data-select]").length);\n'
    out = run_page(app, LISTING_ROUTE, steps)
    assert out["result"] == 0
    _clean(out, kubectl)


def test_the_old_controls_are_gone(kubectl, tmp_path):
    """Fails if the probe, probe all, fill or batch preview and confirm controls come back."""
    app, _ = _app(tmp_path)
    page = _client(app).get("/").text
    for gone in (
        "portdeck-probe-script", "portdeck-fill-script", "data-probe-all", "probe all",
        "portdeck-batch-preview", "portdeck-batch-confirm", "data-port", "data-fill",
    ):
        assert gone not in page, gone
    steps = LIST + 'emit($$("#portdeck-listing-rows button").length);\n'
    out = run_page(app, LISTING_ROUTE, steps)
    assert out["result"] == 0
    _clean(out, kubectl)


def test_the_listing_stacks_at_phone_width():
    """Fails if the phone-width block does not stack the listing's rows."""
    block = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    assert any(
        "#portdeck-listing tr" in line.split(" { ", 1)[0].split(", ")
        and "display: block" in line
        for line in block.splitlines()
    )


def test_the_design_says_the_press_is_the_confirmation():
    """Fails if docs/DESIGN.md does not say the press itself is the confirmation."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "the press itself is the confirmation" in flat


def test_up_serves_the_press_and_serve_never_does(runs, kubectl, monkeypatch, tmp_path):
    """Fails if `up` with page discovery on lacks the press, or `serve` carries it."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", ",".join(CONTEXTS))
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "1")
    assert _run("up") == 0
    assert '<script id="portdeck-press-script">' in runs[0]
    (tmp_path / "services.toml").write_text("")
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: runs.append(_client(app).get("/").text)
    )
    assert _run("serve") == 0
    assert len(runs) == 2
    assert "portdeck-press-script" not in runs[1]
    assert kubectl.calls == []


def test_the_press_script_writes_text_only():
    """Fails if the press script writes markup or sends other than through customFetch."""
    for writer in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert writer not in PRESS_SCRIPT
    assert PRESS_SCRIPT.lower().count("fetch(") == PRESS_SCRIPT.count("customFetch(") == 1
    assert "http" not in PRESS_SCRIPT and "//" not in PRESS_SCRIPT


def test_the_rebuilt_page_keeps_the_press(tmp_path):
    """Fails if the page rebuilt per request with page forwarding on drops the press."""
    services = tmp_path / "services.toml"
    services.write_text("")
    app = build_app(
        (),
        _settings(services, page_forward=True),
        live=dict,
        page_forward=(lambda s: None, lambda s: None),
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )
    assert PRESS_SCRIPT in _client(app).get("/").text


def test_each_added_row_shows_namespace_mark_and_read_only(kubectl, tmp_path):
    """Fails if a press-added row lacks its namespace, the added mark or the read-only mark."""
    app, _ = _app(tmp_path)
    answer = _answer([
        _result("invented-a", "found", "invented-a"),
        _result("invented-c", "no-document", "invented-c"),
    ])
    steps = LIST + _tick(1) + _tick(3) + ENV + PRESS + (
        "emit({rows: [0, 1].map((i) => ({\n"
        '  namespace: cellText(i, "namespace"), service: cellText(i, "service"),\n'
        '  environment: cellText(i, "environment"), forward: cellText(i, "forward"),\n'
        '  added: partText(i, "forward", "added"),\n'
        '  document: cellText(i, "document")}))});\n'
    )
    out = run_page(app, _routes([200, answer]), steps)
    assert out["result"]["rows"] == [
        {
            "namespace": "demo", "service": name, "environment": MARKED,
            "forward": PRESS_ADDED_MARK + PRESS_ADDED_JOIN + CATALOG_BLANK,
            "added": PRESS_ADDED_MARK, "document": CATALOG_BLANK,
        }
        for name in ("invented-a", "invented-c")
    ]
    _clean(out, kubectl)


def test_rows_registered_before_the_press_gain_no_added_mark(kubectl, tmp_path):
    """Fails if a row registered before the press gains the added mark."""
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    app = build_app(
        SERVICES,
        _settings(services),
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )
    answer = _answer([_result("invented-a", "found", "invented-a")])
    steps = LIST + _tick(1) + ENV + PRESS + (
        'const spans = (part) => $$("#portdeck-catalog tbody tr").map((r) =>\n'
        "  r.querySelectorAll('span[data-part=\"' + part + '\"]').length);\n"
        'emit({rows: $$("#portdeck-catalog tbody tr").length,\n'
        '  services: [0, 1, 2].map((i) => cellText(i, "service")),\n'
        '  environments: [0, 1].map((i) => cellText(i, "environment")),\n'
        '  forwards: [0, 1].map((i) => cellText(i, "forward")),\n'
        '  marks: spans("added"), notes: spans("note"),\n'
        '  added: partText(2, "forward", "added")});\n'
    )
    out = run_page(app, _routes([200, answer]), steps)
    result = out["result"]
    assert result["rows"] == 3
    assert result["services"] == ["demo-orders", "sample-billing", "invented-a"]
    assert result["environments"] == [
        "dev " + EDIT_LABEL + " " + REMOVE_LABEL,
        "staging " + READ_ONLY_MARK + " " + EDIT_LABEL + " " + REMOVE_LABEL,
    ]
    for forward in result["forwards"]:
        assert PRESS_ADDED_MARK not in forward
    assert result["marks"] == [0, 0, 1]
    assert result["notes"] == [0, 0, 0]
    assert result["added"] == PRESS_ADDED_MARK
    assert kubectl.calls == []


def test_the_design_names_the_added_row_marks():
    """Fails if docs/DESIGN.md does not name what a press-added row's forward cell says."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "in its forward cell `" + PRESS_ADDED_MARK + "`" in flat
    assert "reload to start it" not in flat


OPEN = (
    '({hidden: $("#portdeck-batch-open").getAttribute("hidden") !== null,\n'
    '  label: $("#portdeck-batch-open").textContent,\n'
    '  ticked: $$("#portdeck-listing-rows input[data-select]")'
    '.filter((b) => b.checked === true).length,\n'
    '  press: $("#portdeck-batch-press").getAttribute("hidden") !== null})'
)


def test_a_written_press_offers_open_portdeck_services(kubectl, tmp_path):
    """Fails if a press that wrote does not clear every tick and offer Open portdeck services."""
    app, _ = _app(tmp_path)
    answer = _answer([
        _result("invented-a", "found", "invented-a"),
        _result("invented-c", "no-document", "invented-c"),
    ])
    steps = (
        LIST + _tick(1) + _tick(3) + ENV + "const before = " + OPEN + ";\n" + PRESS
        + "emit({before: before, after: " + OPEN + "});\n"
    )
    out = run_page(app, _routes([200, answer]), steps)
    before, after = out["result"]["before"], out["result"]["after"]
    assert before["hidden"] is True
    assert after["hidden"] is False
    assert after["label"] == BATCH_OPEN_LABEL
    assert after["ticked"] == 0
    assert BATCH_OPEN_LABEL == "Open portdeck services"
    _clean(out, kubectl)


def test_open_portdeck_services_switches_to_the_services_tab(kubectl, tmp_path):
    """Fails if Open portdeck services does not select the services tab and show its panel."""
    app, _ = _app(tmp_path)
    answer = _answer([_result("invented-a", "found", "invented-a")])
    steps = (
        'await click($("#portdeck-tab-discovery"));\n'
        + LIST + _tick(1) + ENV + PRESS
        + 'const before = $("#portdeck-tab-services").getAttribute("aria-selected");\n'
        + 'await click($("#portdeck-batch-open"));\n'
        + "emit({before: before,\n"
        '  services: $("#portdeck-tab-services").getAttribute("aria-selected"),\n'
        '  discovery: $("#portdeck-tab-discovery").getAttribute("aria-selected"),\n'
        '  servicesHidden: $("#portdeck-panel-services").getAttribute("hidden") !== null,\n'
        '  discoveryHidden: $("#portdeck-panel-discovery").getAttribute("hidden") !== null});\n'
    )
    out = run_page(app, _routes([200, answer]), steps)
    result = out["result"]
    assert result["before"] == "false"
    assert result["services"] == "true"
    assert result["discovery"] == "false"
    assert result["servicesHidden"] is False
    assert result["discoveryHidden"] is True
    _clean(out, kubectl)


def test_a_partly_failed_written_press_clears_every_tick(kubectl, tmp_path):
    """Fails if a press that wrote but failed some rows keeps any tick or hides the open button."""
    app, _ = _app(tmp_path)
    answer = _answer([
        _result("invented-a", "found", "invented-a"),
        _result("invented-b", "not-added", None, "Connection refused"),
        _result("invented-c", "no-document", "invented-c"),
    ])
    steps = LIST + _tick(1) + _tick(2) + _tick(3) + ENV + PRESS + "emit(" + OPEN + ");\n"
    out = run_page(app, _routes([200, answer]), steps)
    assert out["result"]["ticked"] == 0
    assert out["result"]["hidden"] is False
    assert out["result"]["press"] is True
    _clean(out, kubectl)


def test_a_press_that_wrote_nothing_keeps_its_ticks_and_offers_no_open(kubectl, tmp_path):
    """Fails if a press that wrote nothing clears its ticks or offers the open button."""
    app, _ = _app(tmp_path)
    answer = _answer(
        [_result("invented-b", "not-added", None, "Connection refused")], written=False
    )
    steps = LIST + _tick(2) + ENV + PRESS + "emit(" + OPEN + ");\n"
    out = run_page(app, _routes([200, answer]), steps)
    assert out["result"]["ticked"] == 1
    assert out["result"]["hidden"] is True
    _clean(out, kubectl)


def test_a_refused_press_offers_no_open(kubectl, tmp_path):
    """Fails if a refused press offers the open button or clears its tick."""
    app, _ = _app(tmp_path)
    refused = [409, f"refused: changed: {ONE_PRESS_CHANGED}\n"]
    steps = LIST + _tick(1) + ENV + PRESS + "emit(" + OPEN + ");\n"
    out = run_page(app, _routes(refused), steps)
    assert out["result"]["hidden"] is True
    assert out["result"]["ticked"] == 1
    _clean(out, kubectl)


def test_no_served_page_tells_an_added_row_to_reload_to_start(kubectl, tmp_path):
    """Fails if the served page still tells an added row to reload to start it."""
    app, _ = _app(tmp_path)
    assert "reload to start" not in _client(app).get("/").text
    assert kubectl.calls == []
