"""Runs the served page's own inline scripts in Node against the hand-written stand-in
tests/page_dom.js. The page is read only through the app's GET / on the in-process test client;
the scripts' requests are answered from a per-test route table, never by the app.

routes format: {"METHOD /path?query": [[status, body], ...]} (an optional third item is a headers
object); a body that is not a str is sent as JSON, entries are taken in order and the last repeats
once exhausted."""

import json
import os
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    CONTEXTS_SCRIPT,
    CONTEXTS_SECTION,
    DISCOVERY_EMPTY_LINE,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_FIND_ELEMENT,
    LISTING_SCRIPT,
    NAMESPACES_SCRIPT,
    PRESS_PROBING_OFF_LINE,
    _listing_section,
)
from portdeck.registry import Service

PAGE_ORIGIN = "http://127.0.0.1:9123"
DRIVER = Path(__file__).with_name("page_dom.js")
NODE_TIMEOUT = 20
NODE_MISSING = (
    "Node.js is required for the page script tests: no `node` executable was found on PATH"
)
VOID = {"meta", "link", "input", "br", "img"}
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-west",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
DOC = {
    "openapi": "3.0.0",
    "info": {"title": "demo-orders", "version": "1"},
    "paths": {"/orders": {"get": {}, "post": {}}, "/orders/{id}": {"delete": {}}},
}


def node_path() -> str:
    """The node executable on PATH; its absence fails the test with one line, never a skip."""
    node = shutil.which("node")
    if node is None:
        pytest.fail(NODE_MISSING, pytrace=False)
    return node


def served_page(app):
    """The app's own GET / through the in-process test client, from loopback."""
    response = TestClient(app, base_url=PAGE_ORIGIN, client=("127.0.0.1", 50000)).get("/")
    assert response.status_code == 200
    return response


def with_contexts(page: str, allowed: tuple[str, ...] = ()) -> str:
    """A page with no Discovery section, as `up` serves it with probing off."""
    return (
        page.removesuffix(DISCOVERY_EMPTY_LINE).replace(
            EMPTY_CARD_ELEMENT, EMPTY_CARD_FIND_ELEMENT, 1
        )
        + CONTEXTS_SECTION
        + _listing_section(allowed)
        + PRESS_PROBING_OFF_LINE
        + LISTING_SCRIPT
        + NAMESPACES_SCRIPT
        + CONTEXTS_SCRIPT
    )


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = {"tag": "#document", "attrs": {}, "children": []}
        self._stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": {k: "" if v is None else v for k, v in attrs}, "children": []}
        self._stack[-1]["children"].append(node)
        if tag not in VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self._stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i]["tag"] == tag:
                del self._stack[i:]
                return

    def handle_data(self, data):
        self._stack[-1]["children"].append(data)


def page_tree(html: str) -> dict:
    """The served page as nested {"tag", "attrs", "children"} nodes; text nodes are plain str."""
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def page_scripts(tree: dict) -> list[dict]:
    """Every inline <script> with no src and no type, in document order."""
    scripts = [
        e for e in _elements(tree)
        if e["tag"] == "script" and "src" not in e["attrs"] and "type" not in e["attrs"]
    ]
    return [
        {"name": e["attrs"].get("id") or f"script-{n}", "code": _text(e)}
        for n, e in enumerate(scripts)
    ]


def _token(tree: dict) -> str:
    for e in _elements(tree):
        if e["tag"] == "meta" and e["attrs"].get("name") == "portdeck-token":
            return e["attrs"]["content"]
    raise AssertionError("the served page has no portdeck-token meta")


def run_page(app, routes: dict, steps: str, url_hash: str = "") -> dict:
    """Runs the served page's scripts, then steps, in Node; returns the driver's output plus the
    served page token. url_hash is the page's location.hash at load; each history.replaceState URL
    is returned under "replaced"."""
    node = node_path()
    tree = page_tree(served_page(app).text)
    payload = {
        "origin": PAGE_ORIGIN,
        "hash": url_hash,
        "tree": tree,
        "scripts": page_scripts(tree),
        "routes": routes,
        "steps": steps,
    }
    try:
        done = subprocess.run(
            [node, str(DRIVER)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=NODE_TIMEOUT,
            env={"PATH": os.environ.get("PATH", "")},
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"page script did not finish within {NODE_TIMEOUT} s", pytrace=False)
    if done.returncode != 0:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        pytest.fail("page script driver failed: " + (lines[-1] if lines else ""), pytrace=False)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    if out["errors"]:
        pytest.fail("page script raised: " + out["errors"][0], pytrace=False)
    out["token"] = _token(tree)
    return out
