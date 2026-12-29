"""The page's notices and answers: banner, no-match and no-contexts lines, outcome tones, answers."""

import contextlib
from pathlib import Path

import pytest
from page_harness import run_page
from starlette.testclient import TestClient

from portdeck.proxy import (
    ANSWER_SELECTOR,
    CATALOG_EMPTY_ELEMENT,
    CATALOG_EMPTY_ID,
    DISCOVERY_EMPTY_ID,
    DISCOVERY_PATH,
    NARROW_OPEN,
    NOTICE_STYLE,
    ONE_PRESS_ADDABLE,
    ONE_PRESS_NOT_ADDED,
    ONE_PRESS_PATH,
    PAGE_STYLE,
    PRESS_ADDED_AS,
    PRESS_NOT_ADDED,
    PRESS_OUTCOMES,
    PRESS_RENAMED,
    PRESS_RENAMED_TO,
    PRESS_TONES,
    RESULT_TONES,
    SERVICES_READ_HEADER,
    build_app,
)
from portdeck.settings import Settings

LIGHT_OPEN = "@media (prefers-color-scheme: light) {\n"
DARK_OPEN = "@media (prefers-color-scheme: dark) {\n"
SECTION = ".portdeck-panel > section"
BANNER = SECTION + " .portdeck-banner"
TONES = ("ok", "warning", "refused")

CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
CONTEXT = "invented-ctx-west"
QUERY = f"context={CONTEXT}&namespace=demo"
LISTED = DISCOVERY_PATH + "?" + QUERY
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{CONTEXT}"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
ROWS = [
    {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": True},
    {"name": "invented-a", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-b", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-c", "readiness": "ready", "reason": None, "registered": False},
]
DIGEST = "invented-digest"
LISTING_ROUTE = {"GET " + LISTED: [[200, ROWS, {SERVICES_READ_HEADER: DIGEST}]]}
LIST = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
ENV = '$("#portdeck-batch-environment").value = "dev";\n'
PRESS = 'await click($("#portdeck-batch-press"));\n'


def _scheme(name: str) -> str:
    opening = LIGHT_OPEN if name == "light" else DARK_OPEN
    return PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]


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


def _radius(rule: dict[str, str]) -> int:
    return int(rule["border-radius"].removesuffix("px"))


def _box(row: int) -> str:
    return f'$$("#portdeck-listing-rows tr")[{row}].querySelector("input[data-select]")'


def _tick(row: int) -> str:
    return f"{_box(row)}.checked = true;\nawait click({_box(row)});\n"


def _result(name: str, outcome: str, chosen: str | None, reason: str | None = None) -> dict:
    state = {"found": "found", "no-document": "no-document", "not-added": "refused"}[outcome]
    return {
        "context": CONTEXT, "namespace": "demo", "service": name, "state": state,
        "outcome": outcome, "name": chosen, "reason": reason,
    }


def _answer(results, renames=(), written=True, needs=None, next_start=()) -> dict:
    return {
        "results": list(results), "renames": list(renames), "written": written,
        "needs": needs, "next_start": list(next_start),
    }


def _settings(services: Path) -> Settings:
    return Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=CONTEXTS,
        page_discovery=True,
        page_add_service=True,
    )


def _app(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    return build_app(
        (),
        _settings(services),
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )


def test_notice_style_sits_once_after_both_schemes() -> None:
    """Fails if the notice rules are missing, repeated, or not between the schemes and narrow."""
    assert PAGE_STYLE.count(NOTICE_STYLE) == 1
    assert PAGE_STYLE.index(DARK_OPEN) < PAGE_STYLE.index(NOTICE_STYLE)
    assert PAGE_STYLE.index(NOTICE_STYLE) < PAGE_STYLE.index(NARROW_OPEN)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_banner_keeps_warning_fill_and_border_with_normal_text(scheme: str) -> None:
    """Fails if the banner loses its warning fill or border, or its text is not the normal colour."""
    rules = _rules(_scheme(scheme))
    shell = rules["#portdeck-shell"]
    assert rules[BANNER] == {
        "color": "var(--portdeck-text)",
        "background-color": shell["--portdeck-warn-fill"],
        "border-color": shell["--portdeck-warn-border"],
    }


def test_no_match_line_is_centred_in_the_card(tmp_path) -> None:
    """Fails if the no-match line is not centred, shows while empty, or leaves the catalog card."""
    rules = _rules(NOTICE_STYLE)
    assert rules[f"#portdeck-catalog #{CATALOG_EMPTY_ID}"]["text-align"] == "center"
    assert rules[f"#portdeck-catalog #{CATALOG_EMPTY_ID}:empty"] == {"display": "none"}
    app = build_app((), Settings(port=9123, registry_path=tmp_path / "none.toml"))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    text = client.get("/").text
    catalog = text[text.index('<section id="portdeck-catalog">'):]
    assert catalog.index("</table>") < catalog.index(CATALOG_EMPTY_ELEMENT)
    assert catalog.index(CATALOG_EMPTY_ELEMENT) < catalog.index("</section>")


def test_discovery_empty_line_is_a_bordered_note() -> None:
    """Fails if the Discovery no-contexts line is not a bordered, rounded, padded note."""
    rule = _rules(NOTICE_STYLE)["#" + DISCOVERY_EMPTY_ID]
    assert rule["border-width"] == "1px"
    assert rule["border-style"] == "solid"
    assert 6 <= _radius(rule) <= 10
    assert "padding" in rule
    assert rule["border-color"] == "var(--portdeck-border)"


def test_each_row_outcome_has_its_own_palette_colour() -> None:
    """Fails if a row outcome has no rule, shares a colour, or names a colour outside the palette."""
    rules = _rules(NOTICE_STYLE)
    for tone in TONES:
        assert rules[f'{SECTION} [data-outcome="{tone}"]'] == {
            "color": f"var({RESULT_TONES[tone]})"
        }
    colours = [RESULT_TONES[tone] for tone in TONES]
    assert len(set(colours)) == 3
    for scheme in ("light", "dark"):
        shell = _rules(_scheme(scheme))["#portdeck-shell"]
        for colour in colours:
            assert colour in shell


def test_press_tones_cover_every_result_outcome() -> None:
    """Fails if a result outcome has no tone or a tone has no colour."""
    assert set(PRESS_TONES) == set(ONE_PRESS_ADDABLE.values()) | {ONE_PRESS_NOT_ADDED}
    assert set(PRESS_TONES.values()) == set(RESULT_TONES)


def test_press_results_carry_their_outcome_hook(kubectl, tmp_path) -> None:
    """Fails if a press result line lacks its outcome hook, a rename gains one, or a text changes."""
    app = _app(tmp_path)
    answer = _answer(
        [
            _result("invented-a", "found", "invented-a-demo"),
            _result("invented-b", "no-document", "invented-b"),
            _result("invented-c", "not-added", None, "Connection refused"),
        ],
        renames=[{"from": "invented-a", "to": "invented-a-demo"}],
    )
    routes = LISTING_ROUTE | {"POST " + ONE_PRESS_PATH: [[200, answer]]}
    steps = (
        LIST + _tick(1) + _tick(2) + _tick(3) + ENV + PRESS
        + 'emit($$("#portdeck-batch-results li").map((li) =>\n'
        "  [li.textContent, li.dataset.outcome ?? null]));\n"
    )
    out = run_page(app, routes, steps)
    texts = [line[0] for line in out["result"]]
    outcomes = [line[1] for line in out["result"]]
    assert outcomes == ["ok", "warning", "refused", None]
    assert texts == [
        "invented-a: " + PRESS_OUTCOMES["found"] + PRESS_ADDED_AS + "invented-a-demo",
        "invented-b: " + PRESS_OUTCOMES["no-document"] + PRESS_ADDED_AS + "invented-b",
        "invented-c: " + PRESS_NOT_ADDED + "Connection refused",
        PRESS_RENAMED + "invented-a" + PRESS_RENAMED_TO + "invented-a-demo",
    ]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_action_answers_are_small_muted_blocks() -> None:
    """Fails if action answers are not small muted blocks keyed on their status role."""
    assert ANSWER_SELECTOR == '.portdeck-panel > section [role="status"]'
    assert _rules(NOTICE_STYLE)[ANSWER_SELECTOR] == {
        "display": "block",
        "font-size": "0.85em",
        "color": "var(--portdeck-muted)",
    }


def test_notice_selectors_stay_outside_the_viewer() -> None:
    """Fails if a notice rule could reach the API viewer or names the add or listing sections."""
    for selector in _rules(NOTICE_STYLE):
        assert selector == "#portdeck-discovery-empty" or selector.startswith(
            ("#portdeck-catalog ", SECTION + " ")
        )
    assert "portdeck-add" not in NOTICE_STYLE
    assert "portdeck-listing" not in NOTICE_STYLE
