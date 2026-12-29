"""The recent calls view: each row's button, the listed calls, the one chosen call and its send
again, run through tests/page_harness.py. In-process only, invented names only."""

import json
from pathlib import Path

import httpx
import pytest
from page_harness import DOC, PAGE_ORIGIN, SERVICES, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    HISTORY_ANSWERED,
    HISTORY_INEXACT,
    HISTORY_LABEL,
    HISTORY_NONE,
    HISTORY_REDIRECT,
    HISTORY_SEND,
    HISTORY_UNANSWERED,
    REFUSED_HEADER,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SENT = "/proxy/demo-orders/a%2Fb?q=x%20y&q=2&q=1"
JS = """
const view = $("#portdeck-history-view");
const closed = () => $("#portdeck-history").getAttribute("hidden") !== null;
const openView = () => click($$('#portdeck-catalog span[data-part="history"] button')[0]);
const listed = () => $$("#portdeck-history-view li button");
const buttons = () => $$("#portdeck-history-view div button");
const lines = () => $$("#portdeck-history-view p").map((p) => p.textContent);
const parts = () => $$("#portdeck-history-view pre[data-history]")
  .map((p) => [p.dataset.history, p.textContent]);
"""
OPEN = "await openView();\n"
CHOOSE = OPEN + "await click(listed()[0]);\n"
SEND = CHOOSE + "await click(buttons()[0]);\n"


def _call(**changed) -> dict:
    return {
        "method": "POST", "path": "/a%2Fb", "query": "q=x%20y&q=2&q=1", "body": '{"n": 1}',
        "exact": True, "status": 201, "answered": True, **changed,
    }


def _run(calls, steps: str, app=None, **routes) -> dict:
    """One run whose /calls/demo-orders answers calls: a list, or a refusal's [status, text]."""
    listing = calls if calls and isinstance(calls[0], int) else [200, calls]
    table = {
        "GET /status": [[200, []]],
        **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES},
        "GET /calls/demo-orders": [listing],
        **routes,
    }
    return run_page(app or build_app(SERVICES, SETTINGS), table, JS + steps)


def _to(out: dict, prefix: str) -> list[dict]:
    return [c for c in out["calls"] if c["path"].startswith(prefix)]


def test_every_row_opens_its_calls_newest_first():
    """Fails if a row lacks the button, or the view is open early, reordered or unmarked."""
    calls = [_call(method="GET", path="/new", status=502, answered=False), _call(path="/old")]
    out = _run(
        calls,
        "const before = closed();\n" + OPEN
        + "emit({before, after: closed(), listed: listed().map((b) => b.textContent),\n"
        "  heading: $('#portdeck-history-heading').textContent,\n"
        "  buttons: $$('#portdeck-catalog span[data-part=\"history\"] button')\n"
        "    .map((b) => [b.textContent, b.getAttribute('aria-label')])});\n",
    )
    assert out["result"] == {
        "before": True,
        "after": False,
        "listed": ["GET /new 502" + HISTORY_UNANSWERED, "POST /old 201"],
        "heading": HISTORY_LABEL + ": demo-orders",
        "buttons": [[HISTORY_LABEL, f"{HISTORY_LABEL} {s.name}"] for s in SERVICES],
    }


def test_the_query_and_body_show_only_for_the_chosen_call_as_text():
    """Fails if a query or body is on the page unchosen, is read as markup, or choosing sends."""
    call = _call(query="key=invented-query", body="<b>invented-body</b>")
    out = _run(
        [call],
        OPEN + "const before = $$('html')[0].textContent;\n"
        "await click(listed()[0]);\n"
        "emit({before, parts: parts(), bold: $$('#portdeck-history-view b').length});\n",
    )
    result = out["result"]
    assert "POST /a%2Fb 201" in result["before"]
    assert "invented-query" not in result["before"]
    assert "invented-body" not in result["before"]
    assert result["parts"] == [[k, call[k]] for k in ("method", "path", "query", "body")]
    assert result["bold"] == 0
    assert _to(out, "/proxy") == []
    assert len(_to(out, "/calls")) == 1
    assert out["replaced"] == out["pushed"] == []


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ('{"n": 1}', "application/json"),
        ("plain text", "text/plain;charset=UTF-8"),
        ("", None),
    ],
    ids=["json", "text", "empty"],
)
def test_one_press_sends_the_call_once_unchanged(body, content_type):
    """Fails if send again changes the call, sends it other than once, or hides the outcome."""
    out = _run(
        [_call(body=body)],
        SEND + "emit({lines: lines(), parts: parts().length});\n",
        **{"POST " + SENT: [[404, "invented-answer"]]},
    )
    (sent,) = _to(out, "/proxy")
    assert sent == {
        "method": "POST", "path": SENT, "token": out["token"], "request": "1",
        "contentType": content_type, "body": body or None,
    }
    assert out["result"]["lines"][-1] == HISTORY_ANSWERED + "404"
    assert out["result"]["parts"] == 4


@pytest.mark.parametrize(
    ("answer", "line"),
    [
        ([405, "refused: invented\nsecond", {REFUSED_HEADER: "1"}], "refused: invented"),
        ([302, "", {"Location": "/elsewhere"}], HISTORY_REDIRECT),
    ],
    ids=["refusal", "redirect"],
)
def test_a_refusal_or_redirect_is_one_line(answer, line):
    """Fails if a refusal shows more than its first line, or a redirect is followed."""
    out = _run([_call()], SEND + "emit(lines());\n", **{"POST " + SENT: [answer]})
    assert out["result"][-1] == line
    assert len(_to(out, "/proxy")) == 1
    assert out["unrouted"] == []


@pytest.mark.parametrize(
    "changed",
    [{"exact": False}, {"method": "GET"}, {"path": "/a/../b"}, {"query": "q='x'"}],
    ids=["not-whole", "get-with-body", "dot-segments", "quoted-query"],
)
def test_a_call_that_cannot_go_unchanged_is_not_offered(changed):
    """Fails if a call the page would alter can be sent again."""
    out = _run([_call(**changed)], CHOOSE + "emit([lines(), buttons().length]);\n")
    assert out["result"][0][-1] == HISTORY_INEXACT
    assert out["result"][1] == 0
    assert _to(out, "/proxy") == []


@pytest.mark.parametrize(
    ("calls", "line"),
    [([], HISTORY_NONE), ([403, "refused: invented\nsecond"], "refused: invented")],
    ids=["empty", "refused"],
)
def test_no_calls_or_a_refused_listing_is_one_line(calls, line):
    """Fails if an empty or refused listing leaves the view without its one line."""
    out = _run(calls, OPEN + "emit([lines(), listed().length]);\n")
    assert out["result"] == [[line], 0]


def test_removing_the_open_service_closes_the_view(tmp_path, kubectl):
    """Fails if a removed service's calls stay on the page."""
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    out = _run(
        [_call()],
        CHOOSE + "const before = [closed(), parts().length];\n"
        "await click($('button[data-remove=\"demo-orders\"]'));\n"
        "await click($('tr[data-remove-row=\"demo-orders\"] button[data-remove-confirm]'));\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        "emit({before, after: [closed(), view.childNodes.length]});\n",
        app=build_app(SERVICES, settings, services_file=f),
        **{
            "POST " + REMOVE_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented"}]],
            "POST " + REMOVE_APPLY_PATH: [[200, {"name": "demo-orders", "saved": "invented.bak"}]],
        },
    )
    assert out["result"] == {"before": [False, 4], "after": [True, 0]}
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_call_sent_again_reaches_the_service_as_the_first_did():
    """Fails if the listing, the page or the relay changes the method, path, query or body."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    app = build_app(SERVICES, SETTINGS, transport=httpx.MockTransport(handler))
    client = TestClient(app, base_url=PAGE_ORIGIN, client=("127.0.0.1", 50000))
    token = served_page(app).text.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {TOKEN_HEADER: token, REQUEST_HEADER: "1"}
    path = "/proxy/demo-orders/a%2Fb%3Fc//d?q=x%20y&q=2&q=1&empty="
    body = json.dumps({"name": "café ☃"}, ensure_ascii=False).encode()
    client.post(path, headers=headers, content=body)
    calls = client.get("/calls/demo-orders", headers=headers).json()
    out = _run(
        calls,
        SEND + "emit([lines(), buttons()[0].textContent]);\n",
        app=app,
        **{"POST " + path: [[201, ""]]},
    )
    assert out["result"][0][-1] == HISTORY_ANSWERED + "201"
    assert out["result"][1] == HISTORY_SEND
    (sent,) = _to(out, "/proxy")
    client.request(
        sent["method"],
        sent["path"],
        headers={
            TOKEN_HEADER: sent["token"],
            REQUEST_HEADER: sent["request"],
            "Content-Type": sent["contentType"],
        },
        content=sent["body"].encode(),
    )
    first, again = seen
    assert first.content == body
    assert (again.method, again.url.raw_path, again.content) == (
        first.method, first.url.raw_path, first.content,
    )
