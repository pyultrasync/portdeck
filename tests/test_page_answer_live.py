"""Every answer line on the page is a polite live status, served or created by the page script;
kubectl is reached only through the one fake in tests/conftest.py."""

import contextlib

from page_harness import SERVICES, page_tree, served_page

from portdeck.forward import LiveState
from portdeck.proxy import build_app
from portdeck.settings import Settings

CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
KINDS = ("start", "stop", "list", "preview", "add")


def _full_app(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text("")
    settings = Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=CONTEXTS,
        page_forward=True,
        page_discovery=True,
        page_add_service=True,
    )
    return build_app(
        SERVICES,
        settings,
        live=lambda: {"demo-orders": LiveState("running", "")},
        page_forward=(lambda s: None, lambda s: None),
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _is_answer(e: dict) -> bool:
    return e["attrs"].get("id", "").endswith("-answer") or any(
        t.endswith("-answer") for t in e["attrs"].get("class", "").split()
    )


def _answers(node: dict) -> list[dict]:
    return [e for e in _elements(node) if _is_answer(e)]


def _section(tree: dict, ident: str) -> list[dict]:
    return [e for e in _elements(tree) if e["tag"] == "section" and e["attrs"].get("id") == ident]


def _kinds(tree: dict, page_text: str) -> dict:
    kinds = {kind: [] for kind in KINDS}
    for td in (e for e in _elements(tree) if e["tag"] == "td"):
        for button in (e for e in _elements(td) if e["tag"] == "button"):
            action = button["attrs"].get("data-action")
            if action in ("start", "stop"):
                kinds[action].extend(_answers(td))
    kinds["list"] = [a for s in _section(tree, "portdeck-listing") for a in _answers(s)]
    for ident in ("portdeck-add", "portdeck-batch", "portdeck-add-address"):
        found = [a for s in _section(tree, ident) for a in _answers(s)]
        kinds["preview"].extend(found)
        kinds["add"].extend(found)
    return kinds


def _served(tmp_path) -> tuple[dict, str]:
    text = served_page(_full_app(tmp_path)).text
    return page_tree(text), text


def test_each_of_the_six_kinds_has_an_answer_line(tmp_path, kubectl):
    """Fails when start, stop, list, preview or add has no answer line on the page."""
    kinds = _kinds(*_served(tmp_path))
    for kind in KINDS:
        assert kinds[kind], f"no answer line for {kind}"
    assert kubectl.calls == []


def test_every_served_answer_line_is_a_polite_status(tmp_path, kubectl):
    """Fails when a served answer line lacks role="status" or aria-live="polite"."""
    tree, _ = _served(tmp_path)
    answers = _answers(tree)
    assert len(answers) == 10
    for e in answers:
        assert e["attrs"].get("role") == "status", e["attrs"]
        assert e["attrs"].get("aria-live") == "polite", e["attrs"]
    assert kubectl.calls == []


def test_only_answer_lines_are_live_regions(tmp_path, kubectl):
    """Fails when an element other than an answer line is a live region or one is assertive."""
    tree, _ = _served(tmp_path)
    for e in _elements(tree):
        if e["attrs"].get("role") == "status" or "aria-live" in e["attrs"]:
            assert _is_answer(e), e["attrs"]
        assert e["attrs"].get("aria-live") != "assertive"
        assert e["attrs"].get("role") != "alert"
    assert kubectl.calls == []
