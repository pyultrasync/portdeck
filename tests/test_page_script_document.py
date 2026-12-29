"""The served page's own document loading, run in Node on the catalog-only page: a refusal shows
its first line, a 502 is retried on the fake clock, no answer shows LOAD_UNREACHABLE. kubectl is
reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

from page_harness import DOC, SERVICES, run_page

from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOAD_AGAIN,
    CATALOG_LOADED,
    CATALOG_LOADING,
    CATALOG_NOT_LOADED,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    LOAD_GAVE_UP,
    LOAD_UNREACHABLE,
    READ_ONLY_MARK,
    SPEC_FINAL_STATUS,
    build_app,
)
from portdeck.settings import Settings

OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
STATUS = {"GET /status": [[200, []]]}
REFUSAL = "refused: sample-billing document has no openapi key"
DOC_TEXT = json.dumps(DOC)
LOAD_TEXTS = (
    '$$("p").filter((p) => p.parentElement.id !== "portdeck-empty-card")'
    '.map((p) => p.textContent).filter((t) => t !== "")'
)


def _run(routes: dict, steps: str) -> dict:
    out = run_page(build_app(SERVICES, OFF), {**STATUS, **routes}, steps)
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in out["calls"])
    return out


def test_document_loads_and_refusal_shows_first_line(kubectl):
    routes = {
        "GET /spec/demo-orders": [[200, DOC_TEXT]],
        "GET /spec/sample-billing": [[SPEC_FINAL_STATUS, REFUSAL + "\nsecond line"]],
    }
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({document: [partText(0, "document", "outcome"), partText(1, "document", "outcome")],'
        ' operations: [partText(0, "document", "count"), partText(1, "document", "count")],'
        ' environment: cellText(1, "environment"), load: ' + LOAD_TEXTS + ","
        " again: $$('#portdeck-catalog tbody tr')[1].querySelector('button').textContent});\n"
    )
    out = _run(routes, steps)
    document, operations = out["result"]["document"], out["result"]["operations"]
    assert [document[0], operations[0]] == [CATALOG_LOADED, "3"]
    assert document[1].startswith(CATALOG_NOT_LOADED + REFUSAL)
    assert "second line" not in document[1]
    assert operations[1] == CATALOG_BLANK
    assert out["result"]["again"] == CATALOG_LOAD_AGAIN
    assert out["result"]["load"] == []
    assert out["result"]["environment"] == "staging " + READ_ONLY_MARK
    assert document[1] == CATALOG_NOT_LOADED + REFUSAL + " " + CATALOG_LOAD_AGAIN
    assert out["scalar"][0]["call"] == "create"
    for entry in out["scalar"]:
        assert entry["slugs"] == ["demo-orders"]
        assert entry["contents"] == [DOC_TEXT]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_document_retries_after_502(kubectl):
    routes = {
        "GET /spec/demo-orders": [[502, "upstream unreachable: demo-orders"], [200, DOC_TEXT]],
        "GET /spec/sample-billing": [[SPEC_FINAL_STATUS, REFUSAL]],
    }
    steps = (
        "await settle();\n"
        "const first = {load: " + LOAD_TEXTS + ","
        " document: partText(0, \"document\", \"outcome\")};\n"
        f"await tick({LOAD_EVERY_MS});\n"
        "const second = {load: " + LOAD_TEXTS + "};\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({first, second, row: [partText(0, "document", "outcome"),'
        ' partText(0, "document", "count")]});\n'
    )
    out = _run(routes, steps)
    first, second = out["result"]["first"], out["result"]["second"]
    assert first["load"] == []
    assert first["document"] == CATALOG_LOADING
    assert second["load"] == []
    specs = [c for c in out["calls"] if c["path"] == "/spec/demo-orders"]
    assert len(specs) == 2
    assert out["result"]["row"] == [CATALOG_LOADED, "3"]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_document_unreachable_shows_load_unreachable_in_its_row(kubectl):
    routes = {"GET /spec/demo-orders": [[200, DOC_TEXT]]}
    steps = (
        "await settle();\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS + CATALOG_EVERY_MS});\n"
        "emit({load: " + LOAD_TEXTS + ", document: partText(1, \"document\", \"outcome\")});\n"
    )
    out = _run(routes, steps)
    assert "GET /spec/sample-billing" in out["unrouted"]
    assert out["result"]["load"] == []
    assert out["result"]["document"] == (
        CATALOG_NOT_LOADED + LOAD_UNREACHABLE + LOAD_GAVE_UP + " " + CATALOG_LOAD_AGAIN
    )
    assert kubectl.calls == []
