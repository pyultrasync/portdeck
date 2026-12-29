"""The page's always-on content security policy, read as text from the served response."""

import contextlib
import dataclasses
import json
from pathlib import Path

import pytest
from page_harness import _elements, page_tree
from starlette.testclient import TestClient

from portdeck import proxy
from portdeck.proxy import SCALAR_INTEGRITY, VIEWER_ROUTE, _csp_hash, _inline_blocks, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]

OFF = Settings(port=9123, registry_path=Path("/nonexistent"))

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

ADDRESS_SERVICE = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=True,
    address="https://demo-ledger.example",
)

LOADING_ATTRIBUTES = (
    "src", "srcset", "href", "action", "formaction", "poster", "data", "ping",
)


def _client(app):
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _directives(header):
    return {d.split()[0]: d.split()[1:] for d in header.split("; ")}


def _plain(sources):
    return [s for s in sources if not s.startswith("'sha256-")]


@pytest.fixture(params=["serve", "up", "controls", "add", "every", "fill"])
def variant(request, tmp_path):
    services_file = tmp_path / "services.toml"
    if request.param == "serve":
        return build_app(SERVICES, OFF), 'id="portdeck-catalog-script"'
    if request.param == "up":
        return build_app(SERVICES, OFF, live=dict), "gateDocuments"
    if request.param == "controls":
        app = build_app(
            SERVICES,
            dataclasses.replace(OFF, page_forward=True),
            live=dict,
            page_forward=(lambda s: None, lambda s: None),
        )
        return app, 'id="portdeck-forward-script"'
    if request.param == "add":
        app = build_app(
            SERVICES,
            dataclasses.replace(OFF, page_add_service=True),
            services_file=services_file,
        )
        return app, 'id="portdeck-add-script"'
    if request.param == "every":
        app = build_app(
            (*SERVICES, ADDRESS_SERVICE),
            dataclasses.replace(OFF, discovery_contexts=("invented-ctx-east",)),
            live=dict,
            page_forward=(lambda s: None, lambda s: None),
            services_file=services_file,
            list_services=lambda c, n: (),
            spec_probe=True,
            listed_forward=lambda c, n, s: contextlib.nullcontext(),
            list_namespaces=lambda c: (),
            listening=lambda p, s: (),
            list_contexts=lambda: (),
            read_allow_list=lambda held: held,
        )
        return app, 'id="portdeck-contexts"'
    app = build_app(
        SERVICES,
        dataclasses.replace(
            OFF,
            page_add_service=True,
            page_discovery=True,
            discovery_contexts=("invented-ctx-east",),
        ),
        services_file=services_file,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )
    return app, 'id="portdeck-press-script"'


def test_every_page_variant_carries_the_enforcing_policy(variant):
    """Fails if any page variant is served without the enforcing policy or with report-only."""
    app, marker = variant
    response = _client(app).get("/")
    assert response.status_code == 200
    assert marker in response.text
    assert "content-security-policy" in response.headers
    assert "content-security-policy-report-only" not in response.headers


def test_every_inline_block_is_permitted_by_its_own_response(variant):
    """Fails if a script block's hash is missing from its own response or styles are not permitted."""
    app, marker = variant
    response = _client(app).get("/")
    body = response.text
    assert marker in body
    directives = _directives(response.headers["content-security-policy"])
    scripts = _inline_blocks(body, "script")
    styles = _inline_blocks(body, "style")
    assert scripts
    assert styles
    for block in scripts:
        assert _csp_hash(block) in directives["script-src"]
    assert "'unsafe-inline'" in directives["style-src"]


def test_the_directives_and_their_sources():
    """Fails if a directive is added, dropped or given a source beyond its own origin."""
    response = _client(build_app(SERVICES, OFF)).get("/")
    directives = _directives(response.headers["content-security-policy"])
    assert set(directives) == {
        "default-src",
        "script-src",
        "style-src",
        "font-src",
        "img-src",
        "connect-src",
        "object-src",
        "base-uri",
        "frame-ancestors",
    }
    assert directives["default-src"] == ["'self'"]
    assert directives["connect-src"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]
    assert directives["base-uri"] == ["'self'"]
    assert directives["frame-ancestors"] == ["'none'"]
    assert _plain(directives["script-src"]) == ["'self'"]
    assert directives["style-src"] == ["'self'", "'unsafe-inline'"]
    assert directives["font-src"] == ["'self'"]
    assert directives["img-src"] == ["'self'", "data:"]


def test_no_unsafe_wildcard_or_bare_scheme():
    """Fails if unsafe-inline leaves style-src, or the policy carries unsafe-eval, a nonce, a
    wildcard or a scheme."""
    response = _client(build_app(SERVICES, OFF)).get("/")
    header = response.headers["content-security-policy"]
    assert "'unsafe-eval'" not in header
    assert "'nonce-" not in header
    directives = _directives(header)
    for name, sources in directives.items():
        if name != "style-src":
            assert "'unsafe-inline'" not in sources
    for source in directives["script-src"] + directives["connect-src"]:
        assert "*" not in source
        assert not source.endswith(":")


def test_the_page_references_no_outside_host(variant):
    """Fails if any page variant names an outside host to load, link or send to."""
    app, marker = variant
    body = _client(app).get("/").text
    assert marker in body
    elements = list(_elements(page_tree(body)))
    loaded = [e["attrs"] for e in elements if e["tag"] == "script" and "src" in e["attrs"]]
    assert loaded == [{"src": VIEWER_ROUTE, "integrity": SCALAR_INTEGRITY}]
    for element in elements:
        for name, value in element["attrs"].items():
            if name in LOADING_ATTRIBUTES:
                own = value.startswith("/") and not value.startswith("//")
                assert own or value.startswith("data:"), (element["tag"], name, value)
    styles = _inline_blocks(body, "style")
    styles += [e["attrs"]["style"] for e in elements if "style" in e["attrs"]]
    for style in styles:
        assert "url(" not in style
        assert "@import" not in style
    for block in _inline_blocks(body, "script"):
        assert "https://" not in block
    opening = '<script id="portdeck-config" type="application/json">'
    configs = json.loads(body.split(opening, 1)[1].split("</script>", 1)[0])
    assert configs
    for config in configs:
        for url in (config["url"], *(server["url"] for server in config["servers"])):
            assert url.startswith("http://127.0.0.1:9123/")
    assert 'rel="stylesheet"' not in body


def test_no_directive_names_an_outside_host(variant):
    """Fails if any directive of any page variant's policy names a source beyond its own origin."""
    app, marker = variant
    response = _client(app).get("/")
    assert marker in response.text
    directives = _directives(response.headers["content-security-policy"])
    for name, sources in directives.items():
        for source in sources:
            allowed = source in ("'self'", "'none'", "'unsafe-inline'", "data:")
            assert allowed or source.startswith("'sha256-"), (name, source)


def test_injected_blocks_are_not_permitted():
    """Fails if a script block whose text differs from the page's own is permitted by the policy."""
    response = _client(build_app(SERVICES, OFF)).get("/")
    body = response.text
    directives = _directives(response.headers["content-security-policy"])
    for block in _inline_blocks(body, "script"):
        assert _csp_hash(block + "alert(1);") not in directives["script-src"]
    assert _csp_hash("alert(1)") not in directives["script-src"]


def test_data_cannot_open_a_block():
    """Fails if a registry value written into the page opens a script or style block."""
    services = (
        dataclasses.replace(
            SERVICES[0], environment="</script><script>alert(1)</script><style>b{}</style>"
        ),
    )
    injected = _client(build_app(services, OFF)).get("/")
    plain = _client(build_app((SERVICES[0],), OFF)).get("/")
    assert injected.text.count("<script") == plain.text.count("<script")
    assert injected.text.count("<style") == plain.text.count("<style")
    assert _csp_hash("alert(1)") not in injected.headers["content-security-policy"]


def test_the_policy_has_no_setting():
    """Fails if a setting, flag or field can switch off or change the policy."""
    response = _client(build_app(SERVICES, OFF)).get("/")
    assert "content-security-policy" in response.headers
    settings_text = (ROOT / "src" / "portdeck" / "settings.py").read_text()
    assert "CSP" not in settings_text
    assert "POLICY" not in settings_text
    for name in Settings.__dataclass_fields__:
        assert "policy" not in name
        assert "csp" not in name


def test_the_design_records_the_policy():
    """Fails if the design doc stops recording the always-on, hash-based policy."""
    design = (ROOT / "docs" / "DESIGN.md").read_text()
    heading = "### The page's content security policy\n"
    assert design.count(heading) == 1
    section = design.split(heading, 1)[1].split("\n## ", 1)[0].split("\n### ", 1)[0]
    text = " ".join(section.split())
    assert "always on" in text
    assert "'unsafe-inline'" in text
    assert "allow `'self'` and name no outside host" in text
    assert "jsdelivr" not in design
    assert "by hash" in text
    assert "This is deliberate." in text
    assert "no fixed hash can hold" in text
    assert "A browser ignores `'unsafe-inline'` when a hash or nonce is present" in text
    assert "scripts stay hash-only" in text
    assert "VIEWER_STYLE" + "_HASHES" not in design


def test_style_src_allows_unsafe_inline_with_no_hash_or_nonce(variant):
    """Fails if style-src is not exactly self and unsafe-inline."""
    app, marker = variant
    response = _client(app).get("/")
    assert marker in response.text
    sources = _directives(response.headers["content-security-policy"])["style-src"]
    assert sources == ["'self'", "'unsafe-inline'"]
    for source in sources:
        assert not source.startswith(("'sha256-", "'sha384-", "'sha512-", "'nonce-"))


def test_script_src_stays_hash_only(variant):
    """Fails if script-src gains a source beyond self and the body's own hashes."""
    app, marker = variant
    response = _client(app).get("/")
    body = response.text
    assert marker in body
    sources = _directives(response.headers["content-security-policy"])["script-src"]
    own = dict.fromkeys(_csp_hash(b) for b in _inline_blocks(body, "script"))
    assert sources == ["'self'", *own]
    assert "'unsafe-inline'" not in sources
    assert "'unsafe-eval'" not in sources


def test_every_other_directive_is_unchanged(variant):
    """Fails if a directive other than style-src differs from its value before the change."""
    app, marker = variant
    response = _client(app).get("/")
    body = response.text
    assert marker in body
    directives = response.headers["content-security-policy"].split("; ")
    style = directives.pop(2)
    assert style == "style-src 'self' 'unsafe-inline'"
    scripts = " ".join(dict.fromkeys(_csp_hash(b) for b in _inline_blocks(body, "script")))
    assert directives == [
        "default-src 'self'",
        f"script-src 'self' {scripts}",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    ]


def test_viewer_style_hashes_and_texts_are_gone():
    """Fails if the retired style hash constant or a kept style text comes back."""
    name = "VIEWER_STYLE" + "_HASHES"
    assert not hasattr(proxy, name)
    paths = [ROOT / "README.md"]
    for folder in ("src", "tests", "docs"):
        for pattern in ("*.py", "*.md", "*.js", "*.toml"):
            paths.extend((ROOT / folder).rglob(pattern))
    for path in paths:
        assert name not in path.read_text(encoding="utf-8"), path
    for text_name in ("scalar-style.css", "sonner-toasts.css", "scalar-theme.css"):
        assert not any((ROOT / "tests").rglob(text_name))
