"""The card table rules shared by the services and Discovery tables, and the page's one inline icon,
read as text.
"""

import dataclasses
import html
import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.page import _words
from portdeck.proxy import (
    ADDRESS_CHECK_PATH,
    CARD_TABLE_STYLE,
    CONTROL_HEAD,
    DISCOVERY_PANEL_OPEN,
    DISCOVERY_PATH,
    EDIT_APPLY_PATH,
    EDIT_PREVIEW_PATH,
    LISTED_PROBE_PATH,
    NARROW_OPEN,
    ONE_PRESS_PATH,
    PAGE_ICON,
    PAGE_SPACING,
    PAGE_STYLE,
    PROBE_ROUTE,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    SETTINGS_ROUTE,
    _page,
    build_app,
)
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
WHOLE_CELLS = (
    '#portdeck-catalog td[data-col="namespace"]',
    '#portdeck-catalog td[data-col="service"]',
)
WORD = "#portdeck-catalog .portdeck-word"
LONG = "invented-" * 12 + 'end"<b>&'
SWITCHES = (
    "PORTDECK_CONTEXT_DENY",
    "PORTDECK_PAGE_FORWARD",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_DISCOVERY_CONTEXTS",
    "PORTDECK_PAGE_DISCOVERY",
    "PORTDECK_UP_DEFER_FORWARD",
)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the page each one serves."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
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


def _serve(runs: list, monkeypatch) -> int:
    """serve does not catch KeyboardInterrupt, so its runner records the page and returns."""
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: runs.append(_client(app).get("/").text)
    )
    return _run("serve")


def _heads(page: str) -> int:
    after = page.split('<section id="portdeck-catalog">', 1)[1]
    return after.split("</thead>", 1)[0].count('<th scope="col">')


def _rules(text: str) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("@", "}", "<")):
            continue
        selectors, declarations = line.split(" { ", 1)
        declarations = declarations.removesuffix(" }").removesuffix(";")
        pairs = dict(pair.split(": ", 1) for pair in declarations.split("; "))
        for selector in selectors.split(", "):
            rules[selector] = pairs
    return rules


def test_serve_page_carries_the_card_rules_once(runs, kubectl, tmp_path, monkeypatch):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    assert _serve(runs, monkeypatch) == 0
    page = runs[0]
    assert page.count(CARD_TABLE_STYLE) == 1
    assert _heads(page) == 5
    assert "table-layout" not in page
    assert "nth-child" not in page
    assert kubectl.calls == []


def test_up_page_with_the_control_column_carries_the_card_rules(
    runs, kubectl, tmp_path, monkeypatch
):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    assert _run("up") == 0
    page = runs[0]
    assert CONTROL_HEAD in page
    assert page.count(CARD_TABLE_STYLE) == 1
    assert _heads(page) == 6
    assert "table-layout" not in page
    assert kubectl.calls == []


def test_both_tables_are_rounded_full_width_cards():
    r = _rules(CARD_TABLE_STYLE)
    s = ".portdeck-panel > section"
    table = r[s + " table"]
    assert table["width"] == "100%"
    assert table["border-collapse"] == "separate"
    assert table["border-spacing"] == "0"
    radius = _rules(PAGE_SPACING)[s + " table"]["border-radius"]
    assert 6 <= int(radius.removesuffix("px")) <= 10
    head = r[s + " th"]
    assert head["text-transform"] == "uppercase"
    assert head["white-space"] == "nowrap"
    assert head["font-size"].endswith("em")
    assert float(head["font-size"].removesuffix("em")) < 1
    assert head["border-width"] == "0 0 1px 0"
    assert head["border-style"] == "solid"
    assert r[s + " td"]["border-width"] == "0 0 1px 0"
    assert r[s + " tbody tr:last-child > td"] == {"border-bottom-width": "0"}
    for opening in (LIGHT_OPEN, DARK_OPEN):
        scheme = PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]
        scheme_head = _rules(scheme)[s + " th"]
        assert scheme_head["background-color"] == "var(--portdeck-bg)"
        assert scheme_head["color"] == "var(--portdeck-muted)"
    assert all(selector.startswith(s + " ") for selector in r)


def test_card_rules_reach_both_tables():
    block = PAGE_STYLE.split("<style>\n", 1)[1].split(LIGHT_OPEN, 1)[0]
    assert set(_rules(block)) == {*WHOLE_CELLS, WORD}
    page = _page(
        FIXED_TOKEN, (), "127.0.0.1:9123", listing=("invented-ctx-east",), end_leftovers=False
    )
    catalog = page.split('<section id="portdeck-catalog">', 1)[1].split("</section>", 1)[0]
    assert catalog.count("<table") == 1
    assert page.index(DISCOVERY_PANEL_OPEN) < page.index('<section id="portdeck-listing">')
    listing = page.split('<section id="portdeck-listing">', 1)[1].split("</section>", 1)[0]
    assert listing.count("<table") == 1
    assert '<tbody id="portdeck-listing-rows">' in listing
    assert "portdeck-listing" not in PAGE_STYLE.split(NARROW_OPEN, 1)[0]


def test_no_header_rule_wraps_anywhere_or_fixes_a_width():
    for line in PAGE_STYLE.split(NARROW_OPEN, 1)[0].splitlines():
        for selector, rule in _rules(line).items():
            if selector.split()[-1].split(":", 1)[0] != "th":
                continue
            assert not {"width", "min-width", "max-width"} & rule.keys()
            assert rule.get("overflow-wrap") != "anywhere"
            assert rule.get("word-break") not in {"break-all", "break-word"}
    assert "overflow-wrap" not in PAGE_STYLE
    assert "word-break" not in PAGE_STYLE
    assert "table-layout" not in PAGE_STYLE


def test_the_page_carries_one_inline_data_icon(runs, kubectl, tmp_path, monkeypatch):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    runner = cli._run_server
    assert _serve(runs, monkeypatch) == 0
    monkeypatch.setattr(cli, "_run_server", runner)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    assert _run("up") == 0
    pages = [runs[0], runs[1], _client(build_app((), OFF)).get("/").text]
    assert "https://" not in PAGE_ICON
    for page in pages:
        assert page.count("<link") == 1
        assert page.count(PAGE_ICON) == 1
        tag = page.split("<link", 1)[1].split(">", 1)[0]
        assert ' rel="icon"' in tag
        assert tag.split('href="', 1)[1].startswith("data:")
        assert page.index(PAGE_ICON) < page.index("<title>portdeck</title>")


def test_no_route_is_added(tmp_path):
    off_paths = [r.path for r in build_app((), OFF).routes]
    assert off_paths == [
        "/",
        "/spec/{service}",
        "/status",
        "/calls/{service}",
        "/viewer/standalone.js",
        "/proxy/{service}/{path:path}",
    ]
    on = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        page_forward=True,
        page_add_service=True,
        discovery_contexts=("invented-ctx-east",),
        page_discovery=True,
    )
    app = build_app(
        (),
        on,
        live=dict,
        page_forward=(lambda s: None, lambda s: None),
        services_file=tmp_path / "services.toml",
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: None,
    )
    on_paths = [r.path for r in app.routes]
    assert on_paths == [
        "/",
        "/spec/{service}",
        "/status",
        "/calls/{service}",
        "/viewer/standalone.js",
        "/forward/{service}/start",
        "/forward/{service}/stop",
        "/forward/start-all",
        "/services/preview",
        "/services/add",
        SETTINGS_ROUTE,
        EDIT_PREVIEW_PATH,
        EDIT_APPLY_PATH,
        REMOVE_PREVIEW_PATH,
        REMOVE_APPLY_PATH,
        DISCOVERY_PATH,
        PROBE_ROUTE,
        ADDRESS_CHECK_PATH,
        LISTED_PROBE_PATH,
        ONE_PRESS_PATH,
        "/proxy/{service}/{path:path}",
    ]
    assert "/favicon.ico" not in off_paths
    assert "/favicon.ico" not in on_paths


def test_the_page_holds_no_https_address(runs, kubectl, tmp_path, monkeypatch):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    runner = cli._run_server
    assert _serve(runs, monkeypatch) == 0
    monkeypatch.setattr(cli, "_run_server", runner)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    assert _run("up") == 0
    for page in runs:
        assert "https://" not in page


LONG_ENV = "two " + LONG
LONG_SERVICE = dataclasses.replace(SERVICES[0], name=LONG, namespace=LONG, environment=LONG_ENV)
LOAD = {"GET /status": [[200, []]], **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES}}
BOTH_FORMS = pytest.mark.parametrize("controls", [False, True], ids=["serve", "controls"])


def _table_app(tmp_path, controls, services=SERVICES):
    """An add-enabled app as serve builds it, or with the forward controls."""
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    extra = {}
    if controls:
        extra = {"live": dict, "page_forward": (lambda s: None, lambda s: None)}
    settings = Settings(port=9123, registry_path=f, page_add_service=True, page_forward=controls)
    return build_app(services, settings, services_file=f, **extra)


def test_the_whole_value_rules_are_exact():
    """Fails if a value may break inside a word, is cut without an ellipsis, or keeps the wide
    screen's bound at phone width."""
    base, narrow = PAGE_STYLE.split(NARROW_OPEN, 1)
    lines = base.splitlines()
    assert lines.count(
        ", ".join((*WHOLE_CELLS, WORD)) + " { max-width: min(16em, 14vw); overflow: hidden; "
        "text-overflow: ellipsis; white-space: nowrap; }"
    ) == 1
    assert lines.count(WORD + " { display: inline-block; vertical-align: bottom; }") == 1
    rules = _rules(narrow.split("\n}\n", 1)[0])
    for selector in (*WHOLE_CELLS, WORD):
        assert rules[selector] == {"max-width": "100%"}


@BOTH_FORMS
def test_a_first_paint_row_carries_escaped_titles_and_words(kubectl, tmp_path, controls):
    """Fails if a served row loses a value's full-text title, its escaping or a word's span."""
    page = served_page(_table_app(tmp_path, controls, (LONG_SERVICE,))).text
    shown = html.escape(LONG)
    word = '<span class="portdeck-word">'
    assert (
        f'<tr><td data-col="namespace" title="{shown}">{shown}</td>'
        f'<td data-col="service" title="{shown}">{shown}</td>'
        f'<td data-col="environment"><span title="two {shown}">'
        f"{word}two</span> {word}{shown}</span></span></td>"
    ) in page
    assert kubectl.calls == []


@BOTH_FORMS
def test_an_added_row_matches_the_served_row(kubectl, tmp_path, controls):
    """Fails if a row added by the page differs from the served row in its first three cells or
    its column order, or if a row's cells do not match the header."""
    entry = {"name": LONG, "namespace": LONG, "environment": LONG_ENV, "readOnly": False}
    # A cell's first node is its value; the served row's edit and remove buttons come after it.
    steps = (
        f"addRow({json.dumps(entry)});\n"
        "const seen = (row) => ({\n"
        "  columns: row.cells.map((cell) => cell.dataset.col),\n"
        "  cells: row.cells.slice(0, 3).map((cell) => ({\n"
        '    column: cell.dataset.col, title: cell.getAttribute("title"),\n'
        "    text: cell.childNodes[0].textContent,\n"
        '    spans: cell.querySelectorAll("span").map((span) => [\n'
        '      span.getAttribute("title"), span.getAttribute("class"), span.textContent]),\n'
        "  })),\n"
        "});\n"
        'emit({ heads: $$("#portdeck-catalog thead th").length,\n'
        '  rows: $$("#portdeck-catalog tbody tr").map(seen) });\n'
    )
    out = run_page(_table_app(tmp_path, controls, (LONG_SERVICE,)), LOAD, steps)
    served, added = out["result"]["rows"]
    columns = ["namespace", "service", "environment", "forward", "document"]
    if controls:
        columns.append("action")
    assert served["columns"] == added["columns"] == columns
    assert out["result"]["heads"] == len(columns)
    assert added["cells"] == served["cells"] == [
        {"column": "namespace", "title": LONG, "text": LONG, "spans": []},
        {"column": "service", "title": LONG, "text": LONG, "spans": []},
        {
            "column": "environment", "title": None, "text": LONG_ENV,
            "spans": [
                [LONG_ENV, None, LONG_ENV],
                [None, "portdeck-word", "two"],
                [None, "portdeck-word", LONG],
            ],
        },
    ]
    assert kubectl.calls == []


def test_a_new_reason_replaces_the_old_title_and_words(kubectl, tmp_path):
    """Fails if a status read leaves a stale title, adds a second one or splits inside a word."""
    reasons = ["invented-host:18080 is taken", "the invented-tunnel ended early"]
    answers = [
        [[200, [{"name": SERVICES[0].name, "state": "failed", "reason": reason}]]]
        for reason in reasons
    ]
    steps = (
        "const seen = [];\n"
        f"for (const answer of {json.dumps(answers)}) {{\n"
        '  route("GET /status", answer);\n'
        "  await refreshCatalog();\n"
        '  const part = catalogPart(configRows()[0], "forward", "reason");\n'
        "  seen.push({ text: part.textContent,\n"
        '    titles: part.querySelectorAll("span[title]").map((s) => s.getAttribute("title")),\n'
        "    words: part.querySelectorAll('span[class=\"portdeck-word\"]')\n"
        "      .map((s) => s.textContent) });\n"
        "}\n"
        "emit(seen);\n"
    )
    out = run_page(_table_app(tmp_path, False), LOAD, steps)
    assert out["result"] == [
        {"text": reason, "titles": [reason], "words": reason.split(" ")} for reason in reasons
    ]
    assert kubectl.calls == []


def test_no_row_button_sits_inside_a_cut_word(kubectl, tmp_path):
    """Fails if the edit or remove button moves into the environment value's spans."""
    steps = (
        'const env = catalogCell(configRows()[0], "environment");\n'
        "emit({ tags: env.children.map((c) => c.tagName), text: env.textContent,\n"
        "  inside: $$('span[class=\"portdeck-word\"] button').length });\n"
    )
    out = run_page(_table_app(tmp_path, True), LOAD, steps)
    assert out["result"] == {
        "tags": ["SPAN", "BUTTON", "BUTTON"], "text": "dev edit remove", "inside": 0,
    }
    assert kubectl.calls == []


def test_words_split_only_at_spaces():
    """Fails if a hyphen, slash or colon splits a value, or its full text is not the title."""
    (outer,) = page_tree(_words("a-b/c:1 d"))["children"]
    assert outer["attrs"] == {"title": "a-b/c:1 d"}
    first, space, last = outer["children"]
    assert (first["children"], space, last["children"]) == (["a-b/c:1"], " ", ["d"])
    assert first["attrs"] == last["attrs"] == {"class": "portdeck-word"}
