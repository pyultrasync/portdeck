"""The Discovery panel's contexts section under `up`: each context kubectl knows with its mark,
and one added to the allow list in two presses. Every answer the page gets is the running app's
own; the page runs through tests/page_harness.py and kubectl is the one fake in
tests/conftest.py. Invented names only."""

import json
import os
from pathlib import Path

import pytest
from page_harness import run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli, settings_rewrite
from portdeck.forward import REASON_CONTEXTS_FAILED
from portdeck.proxy import (
    CONTEXT_ADD_LABEL,
    CONTEXT_ADDED,
    CONTEXT_ALLOWED,
    CONTEXT_APPLY_PATH,
    CONTEXT_CONFIRM_LABEL,
    CONTEXT_MARKS,
    CONTEXT_NEITHER,
    CONTEXT_PREVIEW_PATH,
    CONTEXT_REFUSED,
    CONTEXT_UNCHANGED,
    CONTEXTS_ID,
    CONTEXTS_NONE,
    CONTEXTS_PATH,
    CONTEXTS_SCRIPT,
    DISCOVERY_DENIED,
    DISCOVERY_PATH,
)

EAST = "invented-ctx-east"
WEST = "invented-ctx-west"
PROD = "invented-ctx-prod"
ODD = 'invented-<b>&"ctx"'
NAMES = (EAST, WEST, PROD, ODD)
WEST_ROW = NAMES.index(WEST)
KEY = "PORTDECK_DISCOVERY_CONTEXTS"
OLD = f"{KEY}={EAST}"
NEW = f"{KEY}={EAST},{WEST}"
TEXT = f"# invented settings\n{OLD}\nPORTDECK_CONTEXT_DENY=*-prod\n"
DESIGN = Path(__file__).parents[1] / "docs" / "DESIGN.md"

READ_KEY = f"GET {CONTEXTS_PATH}"
PREVIEW_KEY = f"POST {CONTEXT_PREVIEW_PATH}"
APPLY_KEY = f"POST {CONTEXT_APPLY_PATH}"

SEE = (
    "const see = () => ({\n"
    f'  rows: $$("#{CONTEXTS_ID}-rows tr").map((row) => ({{\n'
    "    mark: row.dataset.contextMark,\n"
    "    cells: row.cells.slice(0, 2).map((cell) => cell.textContent),\n"
    '    buttons: row.querySelectorAll("button").map(\n'
    '      (b) => [b.textContent, b.getAttribute("aria-label")]),\n'
    "  })),\n"
    f'  lines: $$("#{CONTEXTS_ID}-preview pre").map((pre) => pre.textContent),\n'
    f'  confirm: $$("#{CONTEXTS_ID}-preview button").map((b) => b.textContent),\n'
    f'  answer: $("#{CONTEXTS_ID}-answer").textContent,\n'
    '  offered: $$("#portdeck-listing-context option").map((o) => o.getAttribute("value")),\n'
    "});\n"
    "const seen = [see()];\n"
)
PRESS_ADD = (
    f'await click($$("#{CONTEXTS_ID}-rows tr")[{WEST_ROW}].querySelector("button"));\n'
    "seen.push(see());\n"
)
PRESS_CONFIRM = f'await click($("#{CONTEXTS_ID}-preview button"));\nseen.push(see());\n'
EMIT = "emit(seen);\n"


class Dashboard:
    """One running `up` app, its settings file and a client holding the page's token."""

    def __init__(self, app, path, kubectl):
        self.app = app
        self.path = path
        self.kubectl = kubectl
        self.client = TestClient(
            app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
        )
        token = self.client.get("/").text.split('name="portdeck-token" content="', 1)[1]
        self.headers = {"x-portdeck-token": token.split('"', 1)[0], "x-portdeck-request": "1"}

    def text(self) -> str | None:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else None

    def send(self, method: str, path: str, body: str | None = None, listed=(list(NAMES), 0)):
        """Sends one request while kubectl answers the context names with `listed`."""
        self.kubectl.respond("get-contexts", listed)
        return self.client.request(method, path, headers=self.headers, content=body)

    def read(self, listed=(list(NAMES), 0)):
        return self.send("GET", CONTEXTS_PATH, listed=listed)

    def post(self, path: str, name: str, **more):
        return self.send("POST", path, json.dumps({"context": name, **more}))

    def run(self, routes: dict, steps: str) -> dict:
        """Runs the page on the app's own answers; every request it makes must have one."""
        entries = {key: [[a.status_code, a.text] for a in got] for key, got in routes.items()}
        out = run_page(self.app, entries, SEE + steps + EMIT)
        assert out["unrouted"] == []
        return out


def _calls(out: dict) -> list[str]:
    return [f"{call['method']} {call['path']}" for call in out["calls"]]


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    """Clears the portdeck environment and records each app handed to the server runner."""
    for key in [key for key in os.environ if key.startswith("PORTDECK_")]:
        monkeypatch.delenv(key)
    registry = tmp_path / "services.toml"
    registry.write_text("", encoding="utf-8")
    monkeypatch.setenv("PORTDECK_REGISTRY", str(registry))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    apps = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: apps.append(app))
    return apps


def _run(command: str) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    assert caught.value.code == 0


@pytest.fixture
def launch(recorded, user_settings, kubectl):
    """Starts `up` once on the given settings file text, or on no file, and returns it."""

    def start(text: str | None = TEXT) -> Dashboard:
        if text is not None:
            user_settings.write_text(text, encoding="utf-8")
        _run("up")
        (app,) = recorded
        return Dashboard(app, user_settings, kubectl)

    return start


def test_every_name_is_listed_with_its_mark_and_only_neither_can_be_added(launch):
    """Fails if a name is missing or altered, a mark is wrong, or another row offers add."""
    dashboard = launch()
    out = dashboard.run({READ_KEY: [dashboard.read()]}, "")
    (seen,) = out["result"]
    marks = (CONTEXT_ALLOWED, CONTEXT_NEITHER, CONTEXT_REFUSED, CONTEXT_NEITHER)
    assert seen["rows"] == [
        {
            "mark": mark,
            "cells": [name, CONTEXT_MARKS[mark]],
            "buttons": [[CONTEXT_ADD_LABEL, f"add {name}"]] if mark == CONTEXT_NEITHER else [],
        }
        for name, mark in zip(NAMES, marks, strict=True)
    ]
    assert seen["offered"] == [EAST]
    assert seen["answer"] == ""
    assert _calls(out) == [READ_KEY]


@pytest.mark.parametrize(
    "sink", ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]
)
def test_the_script_writes_no_markup(sink):
    """Fails if the section's script could write a context name as markup."""
    assert sink not in CONTEXTS_SCRIPT


@pytest.mark.parametrize("path", [CONTEXT_PREVIEW_PATH, CONTEXT_APPLY_PATH])
def test_a_denied_name_is_refused_when_asked_directly(launch, path):
    """Fails if the missing button is all that keeps a denied name off the allow list."""
    dashboard = launch()
    proof = settings_rewrite.plan_context(PROD).proof
    answer = dashboard.post(path, PROD, proof=proof)
    assert (answer.status_code, answer.text) == (403, DISCOVERY_DENIED)
    assert dashboard.text() == TEXT


@pytest.mark.parametrize(
    ("text", "lines", "before", "after"),
    [
        (TEXT, f"- {OLD}\n+ {NEW}", [EAST], TEXT.replace(OLD, NEW)),
        (None, f"+ {KEY}={WEST}", [], f"{KEY}={WEST}\n"),
    ],
    ids=["existing-list", "no-file"],
)
def test_two_presses_add_a_context_and_only_the_second_writes(launch, text, lines, before, after):
    """Fails if the change is not shown first, one press writes, or the add needs a reload."""
    dashboard = launch(text)
    first = dashboard.read()
    shown = dashboard.post(CONTEXT_PREVIEW_PATH, WEST)
    written = dashboard.post(CONTEXT_APPLY_PATH, WEST, proof=shown.json()["proof"])
    routes = {READ_KEY: [first, dashboard.read()], PREVIEW_KEY: [shown], APPLY_KEY: [written]}
    dashboard.path.write_text(text or "", encoding="utf-8")
    if text is None:
        # A missing file keeps the list last in force, so a blank one is read first.
        served_page(dashboard.app)
        dashboard.path.unlink()

    out = dashboard.run(routes, PRESS_ADD + PRESS_CONFIRM)
    loaded, previewed, added = out["result"]
    assert loaded["rows"][WEST_ROW]["mark"] == CONTEXT_NEITHER
    assert (loaded["lines"], loaded["confirm"], loaded["offered"]) == ([], [], before)
    assert previewed["lines"] == [lines]
    assert previewed["confirm"] == [CONTEXT_CONFIRM_LABEL + WEST]
    assert previewed["offered"] == before
    assert added["rows"][WEST_ROW] == {
        "mark": CONTEXT_ALLOWED,
        "cells": [WEST, CONTEXT_MARKS[CONTEXT_ALLOWED]],
        "buttons": [],
    }
    assert (added["lines"], added["confirm"]) == ([], [])
    assert added["offered"] == [*before, WEST]
    assert added["answer"] == CONTEXT_ADDED + WEST

    assert _calls(out) == [READ_KEY, PREVIEW_KEY, APPLY_KEY, READ_KEY]
    assert dashboard.text() == text
    for call, expected in zip(out["calls"], [text, text, after, after], strict=True):
        answer = dashboard.send(call["method"], call["path"], call["body"])
        assert answer.status_code == 200, answer.text
        assert dashboard.text() == expected


def test_a_file_edited_since_the_preview_is_left_alone(launch):
    """Fails if apply writes over an edit, or the page keeps the preview or offers the name."""
    dashboard = launch()
    first = dashboard.read()
    shown = dashboard.post(CONTEXT_PREVIEW_PATH, WEST)
    edited = TEXT + "# edited\n"
    dashboard.path.write_text(edited, encoding="utf-8")
    refused = dashboard.post(CONTEXT_APPLY_PATH, WEST, proof=shown.json()["proof"])
    assert refused.status_code == 409
    assert dashboard.text() == edited

    routes = {READ_KEY: [first], PREVIEW_KEY: [shown], APPLY_KEY: [refused]}
    out = dashboard.run(routes, PRESS_ADD + PRESS_CONFIRM)
    loaded, previewed, after = out["result"]
    assert previewed["confirm"] == [CONTEXT_CONFIRM_LABEL + WEST]
    assert after == {**loaded, "answer": refused.text}
    assert len(after["answer"].splitlines()) == 1
    assert (after["lines"], after["confirm"], after["offered"]) == ([], [], [EAST])
    assert _calls(out) == [READ_KEY, PREVIEW_KEY, APPLY_KEY]


def test_an_environment_list_in_force_is_named_and_offers_nothing(launch, monkeypatch):
    """Fails if a name written but not in force is offered, or the reason goes unsaid."""
    monkeypatch.setenv(KEY, EAST)
    dashboard = launch()
    note = cli.SET_OVERRIDDEN.format(key=KEY)
    first = dashboard.read()
    shown = dashboard.post(CONTEXT_PREVIEW_PATH, WEST)
    written = dashboard.post(CONTEXT_APPLY_PATH, WEST, proof=shown.json()["proof"])
    routes = {
        READ_KEY: [first, dashboard.read()],
        PREVIEW_KEY: [shown, dashboard.post(CONTEXT_PREVIEW_PATH, WEST)],
        APPLY_KEY: [written],
    }
    assert dashboard.text() == TEXT.replace(OLD, NEW)

    out = dashboard.run(routes, PRESS_ADD + PRESS_CONFIRM + PRESS_ADD)
    loaded, previewed, added, again = out["result"]
    assert loaded["offered"] == [EAST]
    assert previewed["answer"] == note
    assert added == {**loaded, "answer": f"{CONTEXT_ADDED}{WEST}; {note}"}
    assert again == {**loaded, "answer": f"{CONTEXT_UNCHANGED}{WEST}; {note}"}
    assert _calls(out) == [READ_KEY, PREVIEW_KEY, APPLY_KEY, READ_KEY, PREVIEW_KEY, READ_KEY]


@pytest.mark.parametrize(
    ("listed", "status", "line"),
    [
        (([], 0), 200, CONTEXTS_NONE),
        (FileNotFoundError("kubectl"), 502, REASON_CONTEXTS_FAILED),
    ],
    ids=["no-contexts", "no-kubectl"],
)
def test_no_names_shows_one_line_and_the_listing_still_works(launch, kubectl, listed, status, line):
    """Fails if an empty or failed names listing goes unsaid or breaks the service listing."""
    dashboard = launch()
    names = dashboard.read(listed)
    assert names.status_code == status
    kubectl.respond("services", (["service/demo-orders"], 0))
    path = f"{DISCOVERY_PATH}?context={EAST}&namespace=demo"
    services = dashboard.send("GET", path)
    assert services.status_code == 200, services.text

    steps = (
        f'$("#portdeck-listing-context").value = "{EAST}";\n'
        '$("#portdeck-listing-namespace").value = "demo";\n'
        'await click($("#portdeck-listing-run"));\n'
        'seen.push($("#portdeck-listing-rows").textContent);\n'
    )
    out = dashboard.run({READ_KEY: [names], f"GET {path}": [services]}, steps)
    seen, listing = out["result"]
    assert (seen["rows"], seen["answer"], seen["offered"]) == ([], line, [EAST])
    assert len(line.splitlines()) == 1
    assert "demo-orders" in listing


def test_the_serve_page_has_no_contexts_section(recorded, user_settings):
    """Fails if `serve`, which reaches no cluster, shows the section."""
    user_settings.write_text(TEXT, encoding="utf-8")
    _run("serve")
    (app,) = recorded
    assert CONTEXTS_ID not in served_page(app).text


@pytest.mark.parametrize(
    "phrase",
    [
        "`#portdeck-contexts`",
        "with its mark in words",
        "`CONTEXT_MARKS`",
        "`tests/test_page_contexts.py`",
    ],
)
def test_the_design_describes_the_section(phrase):
    """Fails if the design of record stops describing the section."""
    assert phrase in " ".join(DESIGN.read_text(encoding="utf-8").split())
