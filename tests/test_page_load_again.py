"""The catalog's load again control: one bounded reload of a row's document, never twice."""

import json
from pathlib import Path

from starlette.testclient import TestClient

from portdeck.proxy import CATALOG_LOAD_AGAIN, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SERVICES = (
    Service(
        name="demo-orders",
        context="demo-cluster",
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
        context="demo-cluster",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
LOAD_AGAIN = (
    "function loadAgain(c) {\n"
    "  if (outcomes.get(c.slug) !== null) {\n"
    "    return;\n"
    "  }\n"
    "  retryDocument(c);\n"
    "  showDocuments();\n"
    "}\n"
)
AGAIN_BUTTON = (
    "function againButton(c) {\n"
    "  if (!againButtons.has(c.slug)) {\n"
    '    const button = document.createElement("button");\n'
    '    button.type = "button";\n'
    "    button.textContent = CATALOG_LOAD_AGAIN;\n"
    '    button.addEventListener("click", () => loadAgain(c));\n'
    "    againButtons.set(c.slug, button);\n"
    "  }\n"
    "  return againButtons.get(c.slug);\n"
    "}\n"
)
NULL_BRANCH = (
    "    if (text === null) {\n"
    "      documentCell.replaceChildren(\n"
    '        wordsSpan(CATALOG_NOT_LOADED + reasons.get(c.slug)), " ", againButton(c));\n'
    "      countCell.textContent = CATALOG_BLANK;\n"
    "      return;\n"
    "    }\n"
)
LOADING_BRANCH = (
    "    if (!outcomes.has(c.slug)) {\n"
    "      documentCell.textContent = CATALOG_LOADING;\n"
    "      countCell.textContent = CATALOG_BLANK;\n"
    "      return;\n"
    "    }\n"
)
LOADED_TAIL = (
    "    documentCell.textContent = CATALOG_LOADED;\n"
    "    countCell.textContent = String(counts.get(c.slug));\n"
)


def _page(settings):
    app = build_app(SERVICES, settings)
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client.get("/").text


def _catalog_script(page):
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def _main_script(page):
    return page.rsplit("<script>\n", 1)[1].split("</script>", 1)[0]


def test_the_control_is_offered_only_on_a_row_without_a_document():
    """Fails if the load again control is offered on a loading or loaded row."""
    catalog = _catalog_script(_page(SETTINGS))
    assert NULL_BRANCH in catalog
    assert LOADING_BRANCH in catalog
    assert LOADED_TAIL in catalog
    assert catalog.count(".append(") == 1
    assert catalog.count("againButton(c)") == 2


def test_the_control_is_served_with_every_setting_off():
    """Fails if the load again control is missing with every setting off or with forward on."""
    constant = "const CATALOG_LOAD_AGAIN = " + json.dumps(CATALOG_LOAD_AGAIN) + ";"
    catalog = _catalog_script(_page(SETTINGS))
    for fragment in (LOAD_AGAIN, AGAIN_BUTTON, constant):
        assert fragment in catalog
    forwarding = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
    catalog = _catalog_script(_page(forwarding))
    for fragment in (LOAD_AGAIN, AGAIN_BUTTON, constant):
        assert fragment in catalog


def test_a_press_requests_only_the_same_origin_spec_path_through_customfetch():
    """Fails if a press sends any request other than the spec load through customFetch."""
    page = _page(SETTINGS)
    for function in (LOAD_AGAIN, AGAIN_BUTTON):
        for fragment in ("fetch", "/", "http", "Promise"):
            assert fragment not in function
    assert "  retryDocument(c);\n" in LOAD_AGAIN
    assert (
        "async function retryDocument(c) {\n  outcomes.delete(c.slug);\n"
        "  outcomes.set(c.slug, await loadDocument(c));\n"
    ) in _main_script(page)
    assert page.count('customFetch("/spec/"') == 1
    catalog = _catalog_script(page)
    assert catalog.count("customFetch(") == 1
    assert catalog.count('customFetch("/status")') == 1


def test_a_press_while_a_load_is_in_flight_starts_no_second_load():
    """Fails if a press can start a load while that row's load is in flight."""
    page = _page(SETTINGS)
    assert LOAD_AGAIN.startswith(
        "function loadAgain(c) {\n"
        "  if (outcomes.get(c.slug) !== null) {\n"
        "    return;\n"
        "  }\n"
        "  retryDocument(c);\n"
    )
    assert page.count("outcomes.delete(c.slug);") == 1
    assert page.count("outcomes.set(") == 2
    assert page.count("outcomes.set(c.slug, await loadDocument(c));") == 2
    assert "outcomes.set(c.slug, null" not in page


def test_the_button_is_one_per_row_and_never_a_forward_control():
    """Fails if a row gets more than one button or the button can act as a forward control."""
    assert "againButtons.has(c.slug)" in AGAIN_BUTTON
    assert 'button.type = "button";' in AGAIN_BUTTON
    assert "dataset" not in AGAIN_BUTTON
    assert "data-action" not in AGAIN_BUTTON
    catalog = _catalog_script(_page(SETTINGS))
    assert catalog.count('createElement("button")') == 1


def test_the_design_doc_names_the_control():
    """Fails if docs/DESIGN.md does not describe the load again control."""
    path = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    text = " ".join(path.read_text(encoding="utf-8").split())
    assert "`load again`" in text
    assert "runs the same bounded load once more" in text
    assert "shows no context, target or port, and has no control unless" not in text
