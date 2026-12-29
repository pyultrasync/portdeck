"""The page's inline light and dark colour rules: present once, scoped to portdeck's wrapper,
sections and rail."""

from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    FOOTER_ADDRESS_AT,
    FOOTER_SERVE,
    FOOTER_UP,
    NARROW_OPEN,
    PAGE_ICON,
    PAGE_STYLE,
    RAIL_SCRIPT,
    SERVICES_PANEL_OPEN,
    SHELL_OPEN,
    _gate,
    _page,
    _rail,
    build_app,
)
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
OFF = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
SECTIONS = (".portdeck-panel > section",)
TABLE = (
    ".portdeck-panel > section table",
    ".portdeck-panel > section th",
    ".portdeck-panel > section td",
)
CONTROLS = (
    ".portdeck-panel > section input",
    ".portdeck-panel > section select",
    ".portdeck-panel > section textarea",
    ".portdeck-panel > section button",
)
MARKERS = (
    '.portdeck-panel > section [data-forward-state="forwarding"]',
    '.portdeck-panel > section [data-forward-state="not-forwarding"]',
)
RAIL = ("#portdeck-rail", "#portdeck-rail button")
SHELL = ("#portdeck-shell",)
HOVERS = (
    ".portdeck-panel > section tbody tr:hover > td",
    ".portdeck-panel > section button:hover",
    "#portdeck-rail button:hover",
)
BANNER = (".portdeck-panel > section .portdeck-banner",)
PALETTE_ADDED = {"on", "off", "warn", "bad", "warn-fill", "warn-border", "tag"}
SWITCHES = (
    "PORTDECK_CONTEXT_DENY",
    "PORTDECK_PAGE_FORWARD",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_DISCOVERY_CONTEXTS",
)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    after = PAGE_STYLE.split(opening, 1)[1]
    return after.split("\n}\n", 1)[0]


def _rules(block: str) -> dict[str, set[str]]:
    rules: dict[str, set[str]] = {}
    for line in block.splitlines():
        line = line.strip()
        if not line:
            continue
        selectors, declarations = line.split(" { ")
        declarations = declarations.removesuffix(" }").removesuffix(";")
        names = {part.split(": ")[0] for part in declarations.split("; ")}
        for selector in selectors.split(", "):
            rules[selector] = names
    return rules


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
        pages.append(_client(app).get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    return pages


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_the_page_carries_one_inline_style_block_before_the_catalog():
    text = _client(build_app((), OFF)).get("/").text
    assert text.count("<style>") == 1
    assert text.count(PAGE_STYLE) == 1
    assert text.index(PAGE_STYLE) < text.index('<section id="portdeck-catalog">')


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_each_scheme_sets_text_background_and_border_colours(scheme):
    assert PAGE_STYLE.count(LIGHT_OPEN) == PAGE_STYLE.count(DARK_OPEN) == 1
    block = _scheme(scheme)
    assert f"color-scheme: {scheme};" in block
    rules = _rules(block)
    assert set(rules) == set(SHELL + SECTIONS + TABLE + HOVERS + CONTROLS + MARKERS + BANNER + RAIL)
    for selector, names in rules.items():
        if selector in MARKERS:
            wanted = {"color"}
        elif selector in SHELL + HOVERS:
            wanted = {"background-color"}
        else:
            wanted = {"color", "background-color", "border-color"}
        assert names >= wanted


def test_both_schemes_declare_the_same_colour_names():
    light = _rules(_scheme("light"))["#portdeck-shell"]
    dark = _rules(_scheme("dark"))["#portdeck-shell"]
    assert light == dark
    assert {"--portdeck-" + name for name in PALETTE_ADDED} <= light


def test_no_rule_reaches_the_viewer_or_names_an_optional_section():
    for scheme in ("light", "dark"):
        for selector in _rules(_scheme(scheme)):
            assert selector == "#portdeck-shell" or selector.startswith(
                (".portdeck-panel > section", "#portdeck-rail")
            )
    for fragment in ("#app", 'id="app"', "scalar", "portdeck-add"):
        assert fragment not in PAGE_STYLE.lower()
    assert "portdeck-listing" not in PAGE_STYLE.split(NARROW_OPEN, 1)[0]


def test_nothing_is_fetched_for_style():
    for fragment in ("<link", "@import", "url(", "@font-face", "http", "//"):
        assert fragment not in PAGE_STYLE
    text = _client(build_app((), OFF)).get("/").text
    assert text.count("<link") == text.count(PAGE_ICON) == 1
    for fragment in ("@import", "url(", "@font-face"):
        assert fragment not in text


def test_serve_and_up_with_every_switch_off_carry_the_identical_block(
    runs, kubectl, monkeypatch, tmp_path
):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: runs.append(_client(app).get("/").content)
    )
    assert _run("serve") == 0

    def runner(app, host, port):
        runs.append(_client(app).get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert len(runs) == 2
    for page, mode in zip(runs, (FOOTER_SERVE, FOOTER_UP), strict=True):
        assert page.count(PAGE_STYLE.encode()) == 1
        after_title = page.split(b"<title>portdeck</title>\n", 1)[1]
        between = after_title.split(b'<section id="portdeck-catalog">', 1)[0]
        assert between == (
            (PAGE_STYLE + SHELL_OPEN + _rail(0) + RAIL_SCRIPT + SERVICES_PANEL_OPEN)
            .replace(FOOTER_ADDRESS_AT, "127.0.0.1:9123", 1)
            .replace(FOOTER_SERVE, mode, 1)
            .encode()
        )
        assert b"portdeck-add" not in page
    assert b"portdeck-listing" not in runs[0].replace(PAGE_STYLE.encode(), b"")
    assert runs[1] == with_contexts(_gate(runs[0].decode())).encode()
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("listing", "add", "probe"),
    [
        (("invented-ctx-east",), False, False),
        ((), True, False),
        (("invented-ctx-east",), True, True),
    ],
)
def test_optional_sections_keep_the_one_block(listing, add, probe):
    page = _page(
        FIXED_TOKEN, (), "127.0.0.1:9123", listing=listing, add=add, probe=probe,
        end_leftovers=False,
    )
    assert page.count("<style>") == 1
    assert page.count(PAGE_STYLE) == 1
    assert "portdeck-add" not in PAGE_STYLE
    assert "portdeck-listing" not in PAGE_STYLE.split(NARROW_OPEN, 1)[0]
    if listing:
        assert page.index(PAGE_STYLE) < page.index('<section id="portdeck-listing">')
    if add:
        assert page.index(PAGE_STYLE) < page.index('<section id="portdeck-add">')
