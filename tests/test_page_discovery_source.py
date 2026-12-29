"""Source choice and address form in the page stand-in; kubectl via the conftest fake only."""

import contextlib
import json
from pathlib import Path

from page_harness import SERVICES, page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE,
    ADD_MISSING_MANY,
    ADDRESS_ADD_ID,
    ADDRESS_ADD_SECTION,
    ADDRESS_KEYS_AT,
    ADDRESS_KEYS_SOURCE,
    REQUIRED_MARK,
    SOURCE_CHOICE_ID,
    SOURCE_LABELS,
    SOURCE_SCRIPT,
    SOURCE_SECTION,
    build_app,
)
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
CONTEXT = "invented-ctx-east"
LEDGER = {"name": "demo-ledger", "address": "http://127.0.0.1:18090", "environment": "dev"}
PREVIEW = {"POST /services/preview": [[200, {"entry": "<invented text>", "proof": "invented-proof"}]]}
ADDED = {"POST /services/add": [[200, ADD_DONE + "demo-ledger"]]}
KUBERNETES_FIELDS = [
    "name",
    "context",
    "namespace",
    "target",
    "remotePort",
    "localPort",
    "openapiPath",
    "environment",
]
STATE = (
    "function hiddenOf(id) {\n"
    "  const el = document.getElementById(id);\n"
    "  return el === null ? null : el.getAttribute('hidden') !== null;\n"
    "}\n"
    "function state() {\n"
    f"  const choice = $('#{SOURCE_CHOICE_ID}');\n"
    "  return {\n"
    "    value: choice.value,\n"
    "    options: choice.querySelectorAll('option')"
    ".map((o) => [o.getAttribute('value'), o.textContent]),\n"
    "    hidden: {\n"
    "      listing: hiddenOf('portdeck-listing'),\n"
    "      batch: hiddenOf('portdeck-batch'),\n"
    "      add: hiddenOf('portdeck-add'),\n"
    f"      address: hiddenOf('{ADDRESS_ADD_ID}'),\n"
    "    },\n"
    "  };\n"
    "}\n"
)


def _choose(value: str) -> str:
    return f"await choose($('#{SOURCE_CHOICE_ID}'), {json.dumps(value)});\n"


def _type_address(entry: dict) -> str:
    return "".join(
        f"await typeInto($('#{ADDRESS_ADD_ID} input[data-field=\"{k}\"]'), {json.dumps(v)});\n"
        for k, v in entry.items()
    )


def _add_steps(entry: dict) -> str:
    return (
        _type_address(entry)
        + f"await click($('#{ADDRESS_ADD_ID}-preview'));\n"
        + f"const enabled = !$('#{ADDRESS_ADD_ID}-confirm').disabled;\n"
        + f"await click($('#{ADDRESS_ADD_ID}-confirm'));\n"
        + "const row = $$('#portdeck-catalog tbody tr')[0];\n"
        + "const cell = row === undefined ? null"
        " : row.querySelector('td[data-col=\"namespace\"]');\n"
        + "emit({\n"
        + "  enabled,\n"
        + f"  answer: $('#{ADDRESS_ADD_ID}-answer').textContent,\n"
        + "  rows: rowTexts(),\n"
        + "  first: row === undefined ? null : cellText(0, 'namespace'),\n"
        + "  kind: row === undefined ? null : row.dataset.kind,\n"
        + "  title: cell === null ? null : cell.getAttribute('title'),\n"
        + "});\n"
    )


def _app(tmp_path: Path, listing: bool):
    tmp_path.mkdir(parents=True, exist_ok=True)
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    extra_settings = {"discovery_contexts": (CONTEXT,)} if listing else {}
    settings = Settings(port=9123, registry_path=f, page_add_service=True, **extra_settings)
    extra = (
        {
            "list_services": lambda c, n: (),
            "spec_probe": True,
            "listed_forward": lambda *a: contextlib.nullcontext(),
        }
        if listing
        else {}
    )
    return build_app((), settings, services_file=f, **extra)


def _run(app, steps: str = "", routes: dict | None = None, url_hash: str = "") -> dict:
    out = run_page(app, routes or {}, STATE + steps, url_hash)
    assert out["errors"] == []
    return out


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _children(node: dict) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict)]


def _by_id(tree: dict, id_: str) -> dict:
    found = [e for e in _elements(tree) if e["attrs"].get("id") == id_]
    assert len(found) == 1, id_
    return found[0]


def test_the_choice_has_exactly_two_options(tmp_path):
    """Fails if the choice is not the third child of the Discovery panel, under its own heading,
    or holds other than the Kubernetes cluster and Address (URL) options."""
    tree = page_tree(served_page(_app(tmp_path, True)).text)
    panel = _by_id(tree, "portdeck-panel-discovery")
    section = _children(panel)[2]
    assert section["tag"] == "section"
    assert section["attrs"]["id"] == "portdeck-source"
    assert _children(section)[0]["tag"] == "h2"
    selects = [e for e in _elements(section) if e["tag"] == "select"]
    assert len(selects) == 1
    assert selects[0]["attrs"]["id"] == SOURCE_CHOICE_ID
    options = [(o["attrs"]["value"], _text(o)) for o in _children(selects[0])]
    assert options == [("kubernetes", "Kubernetes cluster"), ("address", "Address (URL)")]
    assert options == list(SOURCE_LABELS.items())


def test_kubernetes_chosen_shows_the_kubernetes_sections(tmp_path):
    """Fails if, with the listing served and nothing recorded, the page does not open on
    Kubernetes cluster with its three sections shown and the address form hidden."""
    steps = (
        "emit({ ...state(), fields: $$('#portdeck-add input[data-field]')"
        ".map((i) => i.dataset.field) });\n"
    )
    result = _run(_app(tmp_path, True), steps)["result"]
    assert result["value"] == "kubernetes"
    assert result["hidden"] == {"listing": False, "batch": False, "add": False, "address": True}
    assert result["fields"] == KUBERNETES_FIELDS


def test_address_chosen_shows_only_the_address_fields(tmp_path):
    """Fails if choosing Address (URL) leaves a Kubernetes section shown, or the address form is
    not name, address, environment and an optional document path."""
    steps = (
        _choose("address")
        + "const inputs = $$('#" + ADDRESS_ADD_ID + " input[data-field]');\n"
        + "emit({ ...state(), fields: inputs.map((i) => [i.dataset.field,"
        " i.getAttribute('required') !== null, i.getAttribute('aria-required')]) });\n"
    )
    app = _app(tmp_path, True)
    result = _run(app, steps)["result"]
    section = _by_id(page_tree(served_page(app).text), ADDRESS_ADD_ID)
    labels = {
        _children(e)[0]["attrs"]["data-field"]: _text(e)
        for e in _elements(section)
        if e["tag"] == "label" and "data-field" in _children(e)[0]["attrs"]
    }
    assert result["hidden"] == {"listing": True, "batch": True, "add": True, "address": False}
    fields = result["fields"]
    assert [f[0] for f in fields] == ["name", "address", "environment", "openapiPath"]
    assert list(labels) == [f[0] for f in fields]
    for field, required, aria in fields:
        if field == "openapiPath":
            assert required is False
            assert aria is None
            assert REQUIRED_MARK not in labels[field]
        else:
            assert required is True
            assert aria == "true"


def test_switching_sends_no_request(tmp_path):
    """Fails if switching the source in either direction sends any request."""
    steps = _choose("address") + _choose("kubernetes") + _choose("address") + "emit(state());\n"
    out = _run(_app(tmp_path, True), steps)
    assert out["result"]["value"] == "address"
    assert out["calls"] == []
    assert out["unrouted"] == []


def test_the_choice_is_recorded_beside_listing_and_tab(tmp_path):
    """Fails if the choice is not recorded in the fragment as source= beside the recorded
    listing and tab, or the page's address keys do not gain source."""
    app = _app(tmp_path, False)
    steps = _choose("kubernetes") + "await click($('#portdeck-tab-services'));\nemit(state());\n"
    out = _run(app, steps, url_hash=f"#context={CONTEXT}&namespace=demo&tab=discovery")
    assert out["replaced"] == [
        f"#context={CONTEXT}&namespace=demo&tab=discovery&source=kubernetes",
        f"#context={CONTEXT}&namespace=demo&tab=services&source=kubernetes",
    ]
    text = served_page(app).text
    assert ADDRESS_KEYS_SOURCE == (
        "const ADDRESS_KEYS = "
        + json.dumps(["context", "namespace", "view", "tab", "source"])
        + ";\n"
    )
    assert text.count(ADDRESS_KEYS_SOURCE) == 1
    assert ADDRESS_KEYS_AT not in text


def test_the_recorded_choice_is_restored(tmp_path):
    """Fails if a recorded source is not restored on opening, an unknown one does not fall back
    to the default, or opening records anything."""
    out = _run(_app(tmp_path / "a", True), "emit(state());\n",
               url_hash="#source=address")
    assert out["result"]["value"] == "address"
    assert out["result"]["hidden"]["add"] is True
    assert out["replaced"] == []
    out = _run(_app(tmp_path / "b", False), "emit(state());\n",
               url_hash="#source=kubernetes")
    assert out["result"]["value"] == "kubernetes"
    assert out["replaced"] == []
    for listing, default in ((True, "kubernetes"), (False, "address")):
        out = _run(_app(tmp_path / f"other-{listing}", listing), "emit(state());\n", url_hash="#source=other")
        assert out["result"]["value"] == default
        assert out["replaced"] == []


def test_no_listing_opens_on_address(tmp_path):
    """Fails if, with the form served and the listing not, the page does not open on
    Address (URL), or with the listing served it does not open on Kubernetes cluster."""
    result = _run(_app(tmp_path, False), "emit(state());\n")["result"]
    assert result["value"] == "address"
    assert result["hidden"]["add"] is True
    assert result["hidden"]["address"] is False
    result = _run(_app(tmp_path, True), "emit(state());\n")["result"]
    assert result["value"] == "kubernetes"


def test_add_off_and_serve_pages_never_reach_the_source_page(tmp_path, monkeypatch):
    """Fails if the serve page, the add switch without a services file or the add switch off
    reaches the source page or carries any part of the choice or the address form."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)

    def apps():
        return (
            build_app(SERVICES, Settings(port=9123, registry_path=Path("/nonexistent"))),
            build_app(
                (), Settings(port=9123, registry_path=f, page_add_service=True)
            ),
            build_app(
                (),
                Settings(
                    port=9123,
                    registry_path=f,
                    page_add_service=False,
                    discovery_contexts=(CONTEXT,),
                ),
                services_file=f,
                list_services=lambda c, n: (),
            ),
        )

    before = [served_page(app).content for app in apps()]

    def refuse(*args, **kwargs):
        raise AssertionError("the source page was reached")

    monkeypatch.setattr("portdeck.page._source_page", refuse)
    after = [served_page(app).content for app in apps()]
    assert after == before
    for page in after:
        text = page.decode()
        for part in (
            SOURCE_SECTION,
            ADDRESS_ADD_SECTION,
            ADDRESS_KEYS_SOURCE,
            SOURCE_SCRIPT[:40],
            SOURCE_CHOICE_ID,
        ):
            assert part not in text
        assert text.count(ADDRESS_KEYS_AT) == 1


def test_the_address_form_previews_and_adds(tmp_path, kubectl):
    """Fails if the address form does not preview then add the typed entry with the page's
    token, or the added row does not show the address's host:port in its first cell."""
    out = _run(_app(tmp_path, False), _add_steps(LEDGER), {**PREVIEW, **ADDED})
    calls = out["calls"]
    assert [(c["method"], c["path"]) for c in calls] == [
        ("POST", "/services/preview"),
        ("POST", "/services/add"),
    ]
    assert json.loads(calls[0]["body"]) == {"entry": LEDGER}
    assert json.loads(calls[1]["body"]) == {"entry": LEDGER, "proof": "invented-proof"}
    for call in calls:
        assert call["token"] == out["token"]
        assert call["request"] == "1"
    result = out["result"]
    assert result["enabled"] is True
    assert result["answer"] == ADD_DONE + "demo-ledger"
    assert result["first"] == "127.0.0.1:18090"
    assert result["kind"] == "address"
    assert result["title"] == LEDGER["address"]
    assert kubectl.calls == []


def test_the_sent_preview_is_accepted_by_the_real_endpoints(tmp_path, kubectl):
    """Fails if the real preview and add endpoints refuse the body the address form sends."""
    client = TestClient(
        _app(tmp_path, False), base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
    )
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    shown = client.post("/services/preview", headers=headers, json={"entry": LEDGER})
    assert shown.status_code == 200, shown.text
    assert shown.json()["entry"] == (
        '\n[[services]]\nname = "demo-ledger"\naddress = "http://127.0.0.1:18090"\n'
        'environment = "dev"\nreadOnly = true\n'
    )
    added = client.post(
        "/services/add",
        headers=headers,
        json={"entry": LEDGER, "proof": shown.json()["proof"]},
    )
    assert added.status_code == 200, added.text
    assert added.text == ADD_DONE + "demo-ledger"
    assert kubectl.calls == []


def test_a_refused_preview_or_add_shows_its_one_line(tmp_path):
    """Fails if a refused preview or add shows more than its answer's first line, leaves the add
    button enabled after a refused preview, or adds a row after a refused add."""
    refused = "refused: invalid: service demo-ledger: address must start with http:// or https://"
    routes = {"POST /services/preview": [[422, refused + "\nsecond line"]]}
    out = _run(_app(tmp_path / "a", False),
               _add_steps(LEDGER), routes)
    assert out["result"]["answer"] == refused
    assert out["result"]["enabled"] is False
    assert [c["path"] for c in out["calls"]] == ["/services/preview"]
    routes = {**PREVIEW, "POST /services/add": [[409, "refused: proof: invented\nsecond line"]]}
    out = _run(_app(tmp_path / "b", False),
               _add_steps(LEDGER), routes)
    assert out["result"]["answer"] == "refused: proof: invented"
    assert out["result"]["rows"] == []


def test_missing_fields_name_only_the_required_ones(tmp_path):
    """Fails if an empty address form sends a request or names the optional document path."""
    steps = (
        f"await click($('#{ADDRESS_ADD_ID}-preview'));\n"
        f"emit($('#{ADDRESS_ADD_ID}-answer').textContent);\n"
    )
    out = _run(_app(tmp_path, False), steps)
    assert out["result"] == ADD_MISSING_MANY + "service name, address, environment label"
    assert out["calls"] == []


def test_a_default_port_is_shown(tmp_path):
    """Fails if an address with no port does not show its scheme's default port."""
    entry = {**LEDGER, "address": "https://invented.example/api"}
    out = _run(_app(tmp_path, False), _add_steps(entry), {**PREVIEW, **ADDED})
    assert out["result"]["first"] == "invented.example:443"
