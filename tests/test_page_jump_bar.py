"""The page carries no section jump links on any variant; every section keeps a unique id."""

from contextlib import nullcontext
from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, served_page

from portdeck import proxy
from portdeck.proxy import CATALOG_OPEN, PAGE, RAIL_SCRIPT, _page, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))


def _children(node: dict) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict)]


def _elements(node: dict):
    for child in _children(node):
        yield child
        yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _tagged(node: dict, tag: str) -> list[dict]:
    return [e for e in _elements(node) if e["tag"] == tag]


def _served(tmp_path: Path) -> str:
    return served_page(build_app(SERVICES, SETTINGS)).text


def _served_all(tmp_path: Path) -> str:
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        discovery_contexts=("invented-ctx-east",),
    )
    app = build_app(
        SERVICES,
        settings,
        services_file=tmp_path / "services.toml",
        list_services=lambda context, namespace: (),
        spec_probe=True,
        listed_forward=lambda *args: nullcontext(),
    )
    return served_page(app).text


def _full(tmp_path: Path) -> str:
    return _page(
        "invented-token",
        SERVICES,
        "127.0.0.1:9123",
        live={},
        listing=("invented-ctx-east",),
        add=True,
        probe=True,
        gated=True,
        refusing=True,
        end_leftovers=False,
    )


def _listing_only(tmp_path: Path) -> str:
    return _page(
        "invented-token",
        SERVICES,
        "127.0.0.1:9123",
        listing=("invented-ctx-east",),
        end_leftovers=True,
    )


def _add_only(tmp_path: Path) -> str:
    return _page("invented-token", SERVICES, "127.0.0.1:9123", add=True, end_leftovers=True)


def _empty(tmp_path: Path) -> str:
    return _page("invented-token", (), "127.0.0.1:9123", end_leftovers=True)


@pytest.fixture(
    params=(_served, _served_all, _full, _listing_only, _add_only, _empty),
    ids=("served", "served_all", "full", "listing_only", "add_only", "empty"),
)
def tree(request, tmp_path) -> dict:
    return page_tree(request.param(tmp_path))


def test_the_page_has_no_jump_bar(tree):
    assert _tagged(tree, "nav") == []
    assert not [a for a in _tagged(tree, "a") if a["attrs"].get("href", "").startswith("#")]


def test_every_section_has_a_unique_non_empty_id(tree):
    sections = _tagged(tree, "section")
    assert sections
    ids = [section["attrs"].get("id", "") for section in sections]
    assert all(ids)
    assert len(set(ids)) == len(ids)


def test_the_jump_bar_names_are_gone():
    for name in ("_jump_bar", "JUMP_LABEL", "JUMP_LINKS"):
        assert not hasattr(proxy, name)
    assert "nav a" not in RAIL_SCRIPT
    assert PAGE.count(CATALOG_OPEN) == 1
