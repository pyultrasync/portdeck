"""The dashboard page's exact bytes on every variant, held as one committed SHA-256 each.

Every input that changes the page's text, and the variants that set it:
- the page token (pinned to FIXED_TOKEN) and the dashboard port (another-port)
- the services: none (empty), Kubernetes and address entries, read-only or not, with or without
  an API document, and text that needs escaping (SERVICES)
- the live forward states: none read (serve), the footer and gate of `up` (up), and the first
  paint of each row with its control (up-controls)
- PORTDECK_REFUSE_NOT_FORWARDED (up-no-refusal) and PORTDECK_UP_END_LEFTOVERS (up-leftovers-off)
- add service (add) and its local ports button (add-local-ports)
- the listing (listing), its namespace choices (listing-namespaces), its probe (listing-probe)
  and the contexts section with an empty allow list (contexts)
- those inputs together (listing-add, listing-add-probe, every, every-empty)

The bytes are the answer of the app's own GET /, so text added while serving is included. The page
embeds no version, time or path. A change meant to alter the page updates the fingerprints here in
the same change; a change that only moves page text never does.
"""

import contextlib
import dataclasses
import hashlib
from pathlib import Path

import pytest
from page_harness import SERVICES as KUBERNETES
from starlette.testclient import TestClient

from portdeck.forward import LiveState
from portdeck.proxy import build_app
from portdeck.registry import Service
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
LEDGER = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=True,
    address="https://demo-ledger.example/api",
)
SERVICES = (
    *KUBERNETES,
    dataclasses.replace(
        KUBERNETES[0], name="demo-plain", openapi_path=None, environment='test & <"trial">'
    ),
    dataclasses.replace(KUBERNETES[0], name="demo-odd"),
    LEDGER,
    dataclasses.replace(
        LEDGER, name="demo-local", openapi_path=None, read_only=False, address="http://[::1]:18090"
    ),
)
STATES = {
    "demo-orders": LiveState("running", ""),
    "sample-billing": LiveState("not-started", ""),
    "demo-plain": LiveState("retrying", ""),
    "demo-odd": LiveState("invented-<state>", ""),
    "demo-ledger": LiveState("running", ""),
    "demo-local": LiveState("not-answering", ""),
}
UP = {"live": lambda: STATES}
CONTROLS = {**UP, "page_forward": (lambda s: None, lambda s: None)}
ADD = {"services_file": Path("/nonexistent")}
LISTING = {"list_services": lambda context, namespace: ()}
NAMESPACES = {**LISTING, "list_namespaces": lambda context: ()}
PROBE = {"spec_probe": True, "listed_forward": lambda c, n, s: contextlib.nullcontext()}
PORTS = {"spec_probe": True, "listening": lambda port, services: ()}
KNOWN = {"list_contexts": lambda: (), "read_allow_list": lambda in_force: in_force}
EVERY = {**CONTROLS, **ADD, **NAMESPACES, **PROBE, **PORTS, **KNOWN}
ALLOWED = {"discovery_contexts": ("invented-ctx-east", "invented-ctx-<west>")}

# name: (services, settings changed, build_app arguments)
VARIANTS = {
    "serve": (SERVICES, {}, {}),
    "empty": ((), {}, {}),
    "another-port": (SERVICES, {"port": 9124}, {}),
    "up": (SERVICES, {}, UP),
    "up-controls": (SERVICES, {}, CONTROLS),
    "up-no-refusal": (SERVICES, {"refuse_not_forwarded": False}, CONTROLS),
    "up-leftovers-off": (SERVICES, {"up_end_leftovers": False}, CONTROLS),
    "add": (SERVICES, {}, ADD),
    "add-local-ports": (SERVICES, {}, {**ADD, **PORTS}),
    "listing": (SERVICES, ALLOWED, LISTING),
    "listing-namespaces": (SERVICES, ALLOWED, NAMESPACES),
    "listing-probe": (SERVICES, ALLOWED, {**LISTING, **PROBE}),
    "listing-add": (SERVICES, ALLOWED, {**LISTING, **ADD}),
    "listing-add-probe": (SERVICES, ALLOWED, {**LISTING, **ADD, **PROBE}),
    "contexts": (SERVICES, {}, {**LISTING, **KNOWN}),
    "every": (SERVICES, ALLOWED, EVERY),
    "every-empty": ((), {}, EVERY),
}
FINGERPRINTS = {
    "serve": "a3990f63400849e901a5f92af5edf7acb7ee7c97e9e521b44df791574a503c43",
    "empty": "d0ea365dfa32635f7d4d82df10c97cc049db95125688f9204e174250827d5b09",
    "another-port": "9ca328eebb3ab480448359c89e7bfc7e1261994f9b8bc805881a3c82d6240477",
    "up": "291ef59b6efa876160d642af2f01836d7789e30f3a5b9d2baf59f18f72efcaf8",
    "up-controls": "2bd1b153f7f85402d4d6a1750dcf94f025852ce73d741315aae47245afff1b4c",
    "up-no-refusal": "02200a0c9869bd33ebc903dedf339fc7f47f0b62ff89b7429e5d08ba46934740",
    "up-leftovers-off": "4181519d9debe5dfcf251985c81d1b0edb2776177a6a018f5757da47d3ff4463",
    "add": "654b461aad31f1a799012fb8863fb659e2dd98445c155b3b3d8f93a7a0d67796",
    "add-local-ports": "7b69768e95781af636f5cb4c11a1322a5b7aa7fc67465c7c7b21c04c9080a31b",
    "listing": "2e8b114e9ae506fe1a53d2efc78e599a1f35d8ef9389201ec568ece227ee3291",
    "listing-namespaces": "2167bd8b2e4b8b3363d3d57904a6353933740fc990a8f39f4a72443efcfcc069",
    "listing-probe": "bdd9f0f4385edf19b5adb65a51882183eb5d775de0d00ac61c2965a47290bc46",
    "listing-add": "3060d2a1d0486922342501985563fd3ae318dd33bb3d3123c539d894b32404a7",
    "listing-add-probe": "bb3e0a47dc42da90beee8c94593721fb638b69f124de7de5b16c94194fa2481f",
    "contexts": "db805f547aafec8eb5554eb487f2bbc1e1987dd8289416f536ce0f3c1ac65d20",
    "every": "eae98b4091484e64b858fb992a58eeb6fabf8ad6f7f19bf10801ff79490a7c9d",
    "every-empty": "b069b1318efe38eef6599e059bfc41bf50a7678f6197c279693a5ee30603cd4f",
}


def _served(name: str) -> bytes:
    """The variant's exact GET / bytes through the in-process test client."""
    services, changed, given = VARIANTS[name]
    settings = dataclasses.replace(SETTINGS, **changed)
    app = build_app(services, settings, **given)
    origin = f"http://127.0.0.1:{settings.port}"
    response = TestClient(app, base_url=origin, client=("127.0.0.1", 50000)).get("/")
    assert response.status_code == 200
    return response.content


def _changed(pages: dict[str, bytes]) -> list[str]:
    """The name of each variant whose bytes do not match its recorded fingerprint."""
    return [n for n, body in pages.items() if hashlib.sha256(body).hexdigest() != FINGERPRINTS[n]]


@pytest.fixture
def pages(monkeypatch) -> dict[str, bytes]:
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    return {name: _served(name) for name in VARIANTS}


def test_every_variant_serves_its_recorded_bytes(pages):
    """Fails, naming each variant, if one byte of its page differs from the recorded page."""
    assert _changed(pages) == []


def test_one_changed_character_names_its_variant(pages):
    """Fails if a one-character change to one variant goes unnoticed or names another variant."""
    for name, body in pages.items():
        assert _changed({**pages, name: body.replace(b"portdeck", b"portdecl", 1)}) == [name]


def test_no_two_variants_serve_the_same_bytes(pages):
    """Fails if a variant stops exercising its own input, so its page equals another's."""
    assert len(set(pages.values())) == len(VARIANTS)
