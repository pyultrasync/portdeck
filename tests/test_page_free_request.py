"""The free-form request: each row's button, the form, its refusals, the one send and its answer,
run through tests/page_harness.py. In-process only, invented names only."""

import json
from dataclasses import astuple, replace
from pathlib import Path

import httpx
import pytest
from page_harness import DOC, PAGE_ORIGIN, SERVICES, run_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    FREE_BAD_BODY,
    FREE_BAD_HEADER,
    FREE_BAD_PATH,
    FREE_BAD_QUERY,
    FREE_LABEL,
    FREE_NO_NAME,
    FREE_SCRIPT,
    HISTORY_ANSWERED,
    HISTORY_REDIRECT,
    HISTORY_SCRIPT,
    LOAD_UNREACHABLE,
    REFUSED_HEADER,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
BARE = replace(SERVICES[0], name="demo-bare", openapi_path=None, local_port=18082)
ALL = (*SERVICES, BARE)
SECRET = "invented-secret-7"
TYPED = {
    "method": "POST",
    "path": "/a%2Fb//c",
    "query": "q=x%20y&q=2&q=1&empty=",
    "headers": f"X-Demo-Typed: {SECRET}\n\nAuthorization: Bearer {SECRET}",
    "body": ' {\n\t"n": 1 }\n\n',
}
UPSTREAM = TYPED["path"] + "?" + TYPED["query"]
SENT = "/proxy/demo-bare" + UPSTREAM
JS = """
const recorded = [];
const pageFetch = window.fetch;
window.fetch = (request) => {
  if (new URL(request.url).pathname.startsWith("/proxy/")) {
    recorded.push({
      headers: [...request.headers], cache: request.cache, redirect: request.redirect,
    });
  }
  return pageFetch(request);
};
const field = (part) => $("#portdeck-free-" + part);
const closed = () => $("#portdeck-free").getAttribute("hidden") !== null;
const rowButtons = () => $$('#portdeck-catalog span[data-part="free"] button');
const openForm = (name) => click(
  rowButtons().find((b) => b.getAttribute("aria-label").endsWith(" " + name)));
const fill = async (typed) => {
  await choose(field("method"), typed.method);
  for (const part of ["path", "query", "headers", "body"]) {
    await typeInto(field(part), typed[part]);
  }
};
const send = () => click(field("send"));
const refusal = () => field("answer").textContent;
const lines = () => $$("#portdeck-free-view p").map((p) => p.textContent);
const shown = () => $$("#portdeck-free-view pre").map((p) => p.textContent);
"""


def _fill(**changed) -> str:
    return f"await fill({json.dumps({**TYPED, **changed})});\n"


OPEN = 'await openForm("demo-bare");\n'
FILLED = OPEN + _fill()
SEND = FILLED + "await send();\n"


def _run(steps: str, app=None, **routes) -> dict:
    table = {
        "GET /status": [[200, []]],
        **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES},
        **routes,
    }
    return run_page(app or build_app(ALL, SETTINGS), table, JS + steps)


def _proxied(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["path"].startswith("/proxy")]


def test_every_row_opens_the_form_and_typing_sends_nothing():
    """Fails if a row lacks the button, the form is open early, or opening or typing sends."""
    out = _run(
        "const before = closed();\n" + FILLED + f"await tick({CATALOG_EVERY_MS});\n"
        "emit({before, after: closed(), heading: field('heading').textContent,\n"
        "  body: field('body').value,\n"
        "  buttons: rowButtons().map((b) => [b.textContent, b.getAttribute('aria-label')])});\n"
    )
    assert out["result"] == {
        "before": True,
        "after": False,
        "heading": FREE_LABEL + ": demo-bare",
        "body": TYPED["body"],
        "buttons": [[FREE_LABEL, f"{FREE_LABEL} {s.name}"] for s in ALL],
    }
    assert _proxied(out) == []


def test_one_press_sends_one_request_exactly_as_typed():
    """Fails if a press sends other than once, or changes or adds to what was typed."""
    out = _run(SEND + "emit(recorded);\n", **{"POST " + SENT: [[201, ""]]})
    assert _proxied(out) == [
        {
            "method": "POST", "path": SENT, "token": out["token"], "request": "1",
            "contentType": None, "body": TYPED["body"],
        }
    ]
    (request,) = out["result"]
    assert dict(request["headers"]) == {
        "x-demo-typed": SECRET,
        "authorization": f"Bearer {SECRET}",
        REQUEST_HEADER: "1",
        TOKEN_HEADER: out["token"],
    }
    assert (request["cache"], request["redirect"]) == ("no-store", "manual")


@pytest.mark.parametrize(
    ("changed", "line"),
    [
        *(
            ({"path": path}, FREE_BAD_PATH)
            for path in ("a", "", "/a/../b", "/a/%2e%2e/b", "/a b", "/a?b=1", "/a#b")
        ),
        *(({"query": query}, FREE_BAD_QUERY) for query in ("q=x y", "q=1#b")),
        *(({"method": method}, FREE_BAD_BODY) for method in ("GET", "HEAD")),
        *(
            ({"headers": headers}, FREE_BAD_HEADER + named)
            for headers, named in (
                (f"Cookie: {SECRET}", "Cookie"),
                (f"Sec-Demo: {SECRET}", "Sec-Demo"),
                (f"X-Forwarded-For: {SECRET}", "X-Forwarded-For"),
                (f"X-Portdeck-Token: {SECRET}", "X-Portdeck-Token"),
                (f"X-Demo-Spaces:  {SECRET}", "X-Demo-Spaces"),
                (f"X-Demo-Trailing: {SECRET} ", "X-Demo-Trailing"),
                (f"X-Demo-Twice: {SECRET}\nx-demo-twice: other", "X-Demo-Twice"),
                (f"X-Demo-Accent: {SECRET}é", "X-Demo-Accent"),
                (f"X Demo: {SECRET}", "X Demo"),
                ("Authorization: Bearer", "Authorization"),
                (SECRET, FREE_NO_NAME),
            )
        ),
    ],
)
def test_what_cannot_go_as_typed_is_refused_in_one_line(changed, line):
    """Fails if the page sends what a browser or the relay would alter, or shows a value."""
    out = _run(
        OPEN + _fill(**changed)
        + "await send();\nemit([refusal(), field('view').childNodes.length]);\n"
    )
    assert out["result"] == [line, 0]
    assert SECRET not in out["result"][0]
    assert _proxied(out) == []


def test_the_answer_shows_as_text_and_stays_until_the_next_send():
    """Fails if an answer is read as markup, or it or the typed body goes before the next send."""
    markup = "<b>invented</b><script>invented()</script>"
    out = _run(
        "const look = () => ({lines: lines(), shown: shown(), body: field('body').value,\n"
        "  markup: $$('#portdeck-free-view b').length + $$('#portdeck-free-view script').length});\n"
        + SEND + "const looks = [look()];\n"
        f"await tick({CATALOG_EVERY_MS});\nlooks.push(look());\n"
        + OPEN + "looks.push(look());\n"
        "await typeInto(field('path'), 'a');\nawait send();\nlooks.push(look());\n"
        "const refused = refusal();\n"
        f"await typeInto(field('path'), {json.dumps(TYPED['path'])});\nawait send();\n"
        "emit({looks, refused, cleared: refusal(), next: look()});\n",
        **{
            "POST " + SENT: [
                [404, markup, {"X-Demo-Markup": markup, "Content-Type": "text/html"}],
                [200, "second", {"Content-Type": "text/plain"}],
            ]
        },
    )
    result = out["result"]
    first = {
        "lines": [HISTORY_ANSWERED + "404", "headers:", "body:"],
        "shown": [f"content-type: text/html\nx-demo-markup: {markup}", markup],
        "body": TYPED["body"],
        "markup": 0,
    }
    assert result["looks"] == [first] * 4
    assert (result["refused"], result["cleared"]) == (FREE_BAD_PATH, "")
    assert result["next"] == {
        **first,
        "lines": [HISTORY_ANSWERED + "200", "headers:", "body:"],
        "shown": ["content-type: text/plain", "second"],
    }
    assert len(_proxied(out)) == 2


@pytest.mark.parametrize(
    ("routes", "line"),
    [
        (
            {"POST " + SENT: [[405, "refused: invented\nsecond", {REFUSED_HEADER: "1"}]]},
            "refused: invented",
        ),
        ({"POST " + SENT: [[302, "", {"Location": "/elsewhere"}]]}, HISTORY_REDIRECT),
        ({}, LOAD_UNREACHABLE),
    ],
    ids=["refusal", "redirect", "unreachable"],
)
def test_a_send_with_no_service_answer_is_one_line(routes, line):
    """Fails if a refusal shows more than one line, a redirect is followed or a send repeats."""
    out = _run(SEND + "emit([lines(), shown()]);\n", **routes)
    assert out["result"] == [[line], []]
    assert len(_proxied(out)) == 1


def test_opening_another_row_clears_the_typed_headers():
    """Fails if headers typed for one service are still in the form for another."""
    out = _run(
        FILLED + "const before = field('headers').value;\n"
        "await openForm('demo-orders');\nconst other = field('headers').value;\n"
        + OPEN + "emit([before, other, field('headers').value]);\n"
    )
    assert out["result"] == [TYPED["headers"], "", ""]


def test_removing_the_open_service_clears_and_hides_the_form(tmp_path, kubectl):
    """Fails if a removed service's form, or the headers typed in it, stay on the page."""
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    out = _run(
        FILLED + "const before = [closed(), field('headers').value];\n"
        "await click($('button[data-remove=\"demo-bare\"]'));\n"
        "await click($('tr[data-remove-row=\"demo-bare\"] button[data-remove-confirm]'));\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        "emit({before, after: [closed(), field('headers').value]});\n",
        app=build_app(ALL, settings, services_file=f),
        **{
            "POST " + REMOVE_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented"}]],
            "POST " + REMOVE_APPLY_PATH: [[200, {"name": "demo-bare", "saved": "invented.bak"}]],
        },
    )
    assert out["result"] == {"before": [False, TYPED["headers"]], "after": [True, ""]}
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_request_reaches_the_service_as_typed_and_its_headers_are_kept_nowhere():
    """Fails if the relay alters the page's request, or a typed header value is kept anywhere."""
    seen: list[httpx.Request] = []
    logged: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    app = build_app(
        ALL, SETTINGS, transport=httpx.MockTransport(handler), request_log=logged.append
    )
    out = _run(SEND + "emit(recorded);\n", app=app, **{"POST " + SENT: [[201, ""]]})
    (sent,) = _proxied(out)
    (recorded,) = out["result"]
    client = TestClient(app, base_url=PAGE_ORIGIN, client=("127.0.0.1", 50000))
    answer = client.request(
        sent["method"],
        sent["path"],
        headers=dict(recorded["headers"]),
        content=sent["body"].encode(),
    )
    assert answer.status_code == 201
    (received,) = seen
    assert received.method == "POST"
    assert received.url.raw_path == UPSTREAM.encode()
    assert received.content == TYPED["body"].encode()
    assert received.headers["x-demo-typed"] == SECRET
    assert received.headers["authorization"] == f"Bearer {SECRET}"
    assert "content-type" not in received.headers

    listing = client.get(
        "/calls/demo-bare", headers={TOKEN_HEADER: out["token"], REQUEST_HEADER: "1"}
    )
    assert [c["body"] for c in listing.json()] == [TYPED["body"]]
    assert SECRET not in listing.text
    (kept,) = app.state.call_history.calls("demo-bare")
    assert SECRET not in str(astuple(kept))
    assert logged
    assert SECRET not in "\n".join(logged)
    assert SECRET not in str(out["replaced"] + out["pushed"])
    for store in ("localStorage", "sessionStorage", "indexedDB", "document.cookie"):
        assert store not in FREE_SCRIPT + HISTORY_SCRIPT
