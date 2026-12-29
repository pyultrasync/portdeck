"""The rail's last line names the mode portdeck was started with and the loopback address it is
served on."""

from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import FOOTER_SERVE, FOOTER_UP, LOOPBACK_HOST, _gate, _page, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
PASS_THROUGH = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)
LANDMARK_PARENTS = {"article", "aside", "main", "nav", "section"}
FIXED_TOKEN = "invented-page-token-" + "0" * 23


def _footers(text: str) -> list[tuple[dict, tuple[str, ...]]]:
    """Every footer node in the page, each with the tags of its ancestors."""
    found = []

    def walk(node: dict, ancestors: tuple[str, ...]) -> None:
        for child in node["children"]:
            if isinstance(child, dict):
                if child["tag"] == "footer":
                    found.append((child, ancestors))
                walk(child, (*ancestors, child["tag"]))

    walk(page_tree(text), ())
    return found


def _footer_text(text: str) -> str:
    footers = _footers(text)
    assert len(footers) == 1
    children = footers[0][0]["children"]
    assert all(isinstance(c, str) for c in children)
    return "".join(children)


def _serve_text() -> str:
    return served_page(build_app(SERVICES, SETTINGS)).text


def _up_text(settings: Settings = SETTINGS) -> str:
    return served_page(build_app(SERVICES, settings, live=dict)).text


def test_serve_page_footer_names_serve_and_the_address():
    """Fails if the serve page's footer does not name serve and the bound address."""
    text = _serve_text()
    assert _footer_text(text) == f"{FOOTER_SERVE} http://127.0.0.1:9123/"
    assert FOOTER_SERVE == "portdeck serve"


def test_up_page_footer_names_up_and_the_address():
    """Fails if the up page's footer does not name up and the bound address."""
    text = _up_text()
    assert _footer_text(text) == f"{FOOTER_UP} http://127.0.0.1:9123/"
    assert FOOTER_UP == "portdeck up"


def test_the_address_is_the_configured_port():
    """Fails if the footer's port is not the configured dashboard port."""
    settings = Settings(port=9200, registry_path=Path("/nonexistent"))
    client = TestClient(
        build_app(SERVICES, settings), base_url="http://127.0.0.1:9200", client=("127.0.0.1", 50000)
    )
    footer = _footer_text(client.get("/").text)
    assert footer.endswith("http://127.0.0.1:9200/")
    assert "9123" not in footer


def test_up_page_is_the_serve_page_with_the_gate(monkeypatch):
    """Fails if the up page differs from the gated serve page, footer included; the refused rows
    are off, as in tests/test_page_forward_gate.py, so the gate is the only difference."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    assert _up_text(PASS_THROUGH) == _gate(_serve_text())


@pytest.mark.parametrize(
    "render",
    [
        _serve_text,
        _up_text,
        lambda: _page(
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
        ),
        lambda: _page("invented-token", (), "127.0.0.1:9123", end_leftovers=True),
    ],
    ids=["serve", "up", "full", "empty"],
)
def test_the_footer_is_one_top_level_contentinfo_landmark(render):
    """Fails if the page has other than one footer, inside a landmark, or holding an element."""
    footers = _footers(render())
    assert len(footers) == 1
    node, ancestors = footers[0]
    assert not LANDMARK_PARENTS & set(ancestors)
    assert all(isinstance(c, str) for c in node["children"])


@pytest.mark.parametrize(
    "render",
    [
        _serve_text,
        _up_text,
        lambda: _page(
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
        ),
        lambda: _page("invented-token", (), "127.0.0.1:9123", end_leftovers=True),
    ],
    ids=["serve", "up", "full", "empty"],
)
def test_the_footer_is_the_rail_last_line(render):
    """Fails if the footer is not the rail's last element, inside the rail body, naming one mode
    and the loopback address on one line."""
    tree = page_tree(render())
    rail = next(e for e in _all_elements(tree) if e["attrs"].get("id") == "portdeck-rail")
    walked = list(_walk_with_parent(rail))
    last, parent = walked[-1]
    footers = [e for e, _ in walked if e["tag"] == "footer"]
    assert footers == [last]
    assert parent["attrs"].get("id") == "portdeck-rail-body"
    assert all(isinstance(c, str) for c in last["children"])
    text = "".join(last["children"])
    assert "\n" not in text
    prefixes = [
        mode + " http://127.0.0.1:"
        for mode in (FOOTER_SERVE, FOOTER_UP)
        if text.startswith(mode + " http://127.0.0.1:")
    ]
    assert len(prefixes) == 1
    port, slash = text.removeprefix(prefixes[0]).split("/", 1)
    assert port.isdigit()
    assert slash == ""


def _all_elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _all_elements(child)


def _walk_with_parent(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child, node
            yield from _walk_with_parent(child)


def _command_footer(tmp_path, monkeypatch, command: str, interrupt: bool):
    path = tmp_path / "services.toml"
    path.write_text(cli.EMPTY_SERVICES, encoding="utf-8")
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    records = []

    def runner(app, host, port):
        client = TestClient(app, base_url=f"http://{host}:{port}", client=("127.0.0.1", 50000))
        records.append((host, port, client.get("/").text))
        if interrupt:
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as exited:
        cli.main([command])
    assert exited.value.code == 0
    assert len(records) == 1
    host, port, text = records[0]
    assert host == LOOPBACK_HOST
    assert port == 9123
    return host, port, _footer_text(text)


def test_serve_command_footer_names_the_bound_address(tmp_path, monkeypatch):
    """Fails if serve's page footer does not name the address serve binds."""
    host, port, footer = _command_footer(tmp_path, monkeypatch, "serve", interrupt=False)
    assert footer == f"{FOOTER_SERVE} http://{host}:{port}/"


def test_up_command_footer_names_the_bound_address(tmp_path, monkeypatch, kubectl):
    """Fails if up's page footer does not name the address up binds."""
    host, port, footer = _command_footer(tmp_path, monkeypatch, "up", interrupt=True)
    assert footer == f"{FOOTER_UP} http://{host}:{port}/"
    assert kubectl.calls == []
