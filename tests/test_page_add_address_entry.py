"""The page previews and adds address entries, one at a time or several in one request, and the
running app serves each at once. In-process only; kubectl is reached only through the one fake
in tests/conftest.py, the address check is an injected function that only marks state, and no
test resolves a host name or reaches an address."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import forward, registry, writer
from portdeck.forward import REASON_ANSWERED
from portdeck.proxy import build_app
from portdeck.registry import Service, load_registry
from portdeck.settings import Settings

ORDERS_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
LEDGER_ADDRESS = "http://127.0.0.1:18090"
AUDIT_ADDRESS = "https://invented.example/api"
LEDGER = {"name": "demo-ledger", "address": LEDGER_ADDRESS, "environment": "dev"}
AUDIT = {"name": "sample-audit", "address": AUDIT_ADDRESS, "environment": "dev"}
INVENTED_A = {
    "name": "invented-a",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-a",
    "remotePort": 8080,
    "environment": "dev",
}
KEY_VALUES = {
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/demo-ledger",
    "remotePort": 8080,
    "localPort": 18091,
}
INVALID_HEAD = "refused: invalid: "


def _services_file(tmp_path: Path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(ORDERS_TOML)
    return path


class Page:
    """One app over the services file, its test client and the page's token."""

    def __init__(self, path: Path):
        stop = forward.Stop()
        settings = Settings(port=9123, registry_path=path, page_add_service=True)
        app = build_app(
            load_registry(path),
            settings,
            services_file=path,
            address_check=lambda s: stop.mark(s.name, "running", REASON_ANSWERED),
            address_states=stop.live,
        )
        self.client = TestClient(
            app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
        )
        page = self.client.get("/").text
        self.token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]

    def _post(self, route: str, body: dict):
        headers = {"x-portdeck-token": self.token, "x-portdeck-request": "1"}
        return self.client.post(route, headers=headers, json=body)

    def status(self) -> dict[str, dict]:
        response = self.client.get("/status", headers={"x-portdeck-token": self.token})
        assert response.status_code == 200
        return {row["name"]: row for row in response.json()}

    def preview(self, body: dict):
        return self._post("/services/preview", body)

    def add(self, body: dict):
        """Preview, then add with the same body plus the answered proof; both answers."""
        shown = self.preview(body)
        assert shown.status_code == 200, shown.text
        return shown, self._post("/services/add", body | {"proof": shown.json()["proof"]})


def _body(entries: list[dict], batch: bool) -> dict:
    return {"entries": entries} if batch else {"entry": entries[0]}


def test_previewing_one_address_entry_renders_it_with_no_local_port(tmp_path, kubectl):
    """Fails if the preview of an address entry is not name, address, environment and
    readOnly in that order, carries a localPort, or writes the file."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    shown = page.preview({"entry": LEDGER})
    assert shown.status_code == 200
    text = shown.json()["entry"]
    assert text == (
        '\n[[services]]\nname = "demo-ledger"\naddress = "http://127.0.0.1:18090"\n'
        'environment = "dev"\nreadOnly = true\n'
    )
    assert "localPort" not in text
    assert path.read_bytes() == before
    assert kubectl.calls == []


@pytest.mark.parametrize("openapi_path", [None, "/openapi.json"])
def test_adding_one_address_entry_appends_the_previewed_text(tmp_path, kubectl, openapi_path):
    """Fails if add answers other than 'service added', the file is not the earlier bytes plus
    the previewed text, or the entry does not load as an address service with no Kubernetes
    field."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    entry = LEDGER if openapi_path is None else LEDGER | {"openapiPath": openapi_path}
    page = Page(path)
    shown, added = page.add({"entry": entry})
    assert added.status_code == 200
    assert added.text == "service added: demo-ledger"
    assert path.read_bytes() == before + shown.json()["entry"].encode("utf-8")
    assert load_registry(path)[-1] == Service(
        name="demo-ledger",
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path=openapi_path,
        environment="dev",
        read_only=True,
        address=LEDGER_ADDRESS,
    )
    assert kubectl.calls == []


def test_two_address_entries_added_one_at_a_time_are_both_served(tmp_path, kubectl):
    """Fails if a second address entry is not joined to the running app, /status does not
    name both, or either accepts a write method."""
    page = Page(_services_file(tmp_path))
    for entry in (LEDGER, AUDIT):
        _, added = page.add({"entry": entry})
        assert added.text == f"service added: {entry['name']}"
    assert {"demo-ledger", "sample-audit"} <= set(page.status())
    for name in ("demo-ledger", "sample-audit"):
        refused = page._post(f"/proxy/{name}/x", {})
        assert refused.status_code == 405
        assert refused.text == f"refused: {name} is read-only"
    assert kubectl.calls == []


@pytest.mark.parametrize("batch", [False, True])
def test_an_address_with_a_user_name_is_refused_in_one_line(tmp_path, kubectl, batch):
    """Fails if an address carrying a user name is accepted, or refused other than in the
    loader's one line, or anything is written."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    entry = LEDGER | {"address": "http://user@127.0.0.1:18090"}
    refused = page.preview(_body([entry], batch))
    assert refused.status_code == 422
    assert refused.text == (
        INVALID_HEAD
        + ("entry 1: " if batch else "")
        + "service demo-ledger: address must not carry a user name or password"
    )
    assert "\n" not in refused.text
    assert path.read_bytes() == before
    assert kubectl.calls == []


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("key", registry.KUBERNETES_KEYS)
def test_an_address_beside_a_kubernetes_key_is_refused(tmp_path, kubectl, key, batch):
    """Fails if an address entry carrying any Kubernetes key is accepted, or refused other than
    in the loader's one line, or anything is written."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    refused = page.preview(_body([LEDGER | {key: KEY_VALUES[key]}], batch))
    assert refused.status_code == 422
    assert refused.text == (
        INVALID_HEAD
        + ("entry 1: " if batch else "")
        + f"service demo-ledger: address cannot be set together with {key}"
    )
    assert path.read_bytes() == before
    assert kubectl.calls == []


def test_a_read_write_address_entry_needs_the_write_confirmation(tmp_path, kubectl):
    """Fails if a read-write address entry is accepted without confirmWrite, written when
    refused, or refused with confirmWrite true."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    entry = LEDGER | {"readOnly": False}
    refused = page.preview({"entry": entry})
    assert refused.status_code == 422
    assert writer.WRITE_UNCONFIRMED in refused.text
    assert "\n" not in refused.text
    assert path.read_bytes() == before
    shown, added = page.add({"entry": entry, writer.WRITE_CONFIRM: True})
    assert added.status_code == 200
    assert "readOnly = false" in shown.json()["entry"]
    assert kubectl.calls == []


def test_added_address_services_report_the_checked_state(tmp_path, kubectl):
    """Fails if, after two adds, a page load does not check each address service or /status
    does not report each as running with the answered reason."""
    page = Page(_services_file(tmp_path))
    for entry in (LEDGER, AUDIT):
        page.add({"entry": entry})
    assert page.client.get("/").status_code == 200
    states = page.status()
    for name in ("demo-ledger", "sample-audit"):
        assert states[name]["state"] == "running"
        assert states[name]["reason"] == REASON_ANSWERED
    assert kubectl.calls == []


MIXED = [LEDGER, INVENTED_A, AUDIT]


def test_a_batch_preview_proposes_a_port_only_for_the_kubernetes_entry(tmp_path, kubectl):
    """Fails if an address entry in a batch gets a proposed localPort, or the Kubernetes entry
    does not get the lowest free one."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    shown = Page(path).preview({"entries": MIXED})
    assert shown.status_code == 200
    previewed = shown.json()["entries"]
    assert [("localPort" in p["values"]) for p in previewed] == [False, True, False]
    assert previewed[1]["values"]["localPort"] == 18081
    assert "localPort" not in previewed[0]["entry"]
    assert "localPort" not in previewed[2]["entry"]
    assert path.read_bytes() == before
    assert kubectl.calls == []


def test_a_mixed_batch_is_written_in_one_write(tmp_path, kubectl, monkeypatch):
    """Fails if a batch holding address entries is not appended in one write of the previewed
    texts, or the answer does not name every entry in order."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    synced = []
    real_fsync = writer.os.fsync
    monkeypatch.setattr(writer.os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd)))
    shown, added = page.add({"entries": MIXED})
    assert len(synced) == 1
    texts = [p["entry"] for p in shown.json()["entries"]]
    assert path.read_bytes() == before + "".join(texts).encode("utf-8")
    assert added.status_code == 200
    assert added.text == "services added: demo-ledger, invented-a, sample-audit"
    assert kubectl.calls == []


def test_a_mixed_batch_is_served_at_once(tmp_path, kubectl):
    """Fails if, after a mixed batch, an address service accepts a write method, or /status
    does not name every service with each address one checked and the forward not started."""
    page = Page(_services_file(tmp_path))
    _, added = page.add({"entries": MIXED})
    assert added.status_code == 200
    for name in ("demo-ledger", "sample-audit"):
        refused = page._post(f"/proxy/{name}/x", {})
        assert refused.status_code == 405
        assert refused.text == f"refused: {name} is read-only"
    assert page.client.get("/").status_code == 200
    states = page.status()
    assert set(states) == {"demo-orders", "demo-ledger", "invented-a", "sample-audit"}
    assert states["demo-ledger"]["state"] == "running"
    assert states["sample-audit"]["state"] == "running"
    assert states["invented-a"]["state"] == "not-started"
    assert kubectl.calls == []


@pytest.mark.parametrize(
    "second",
    [AUDIT | {"address": "http://user@127.0.0.1:18092"}, AUDIT | {"namespace": "demo"}],
)
def test_a_batch_refuses_a_bad_second_entry_by_number(tmp_path, kubectl, second):
    """Fails if a batch whose second address entry is invalid is accepted, refused without
    the entry's number or in more than one line, or anything is written."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    refused = Page(path).preview({"entries": [LEDGER, second]})
    assert refused.status_code == 422
    assert refused.text.startswith(INVALID_HEAD + "entry 2: ")
    assert "\n" not in refused.text
    assert path.read_bytes() == before
    assert kubectl.calls == []


def test_a_batch_with_a_read_write_address_entry_needs_the_write_confirmation(
    tmp_path, kubectl
):
    """Fails if a batch holding a read-write address entry is written without confirmWrite,
    or refused with it."""
    path = _services_file(tmp_path)
    before = path.read_bytes()
    page = Page(path)
    entries = [LEDGER | {"readOnly": False}, AUDIT]
    refused = page.preview({"entries": entries})
    assert refused.status_code == 422
    assert writer.WRITE_UNCONFIRMED in refused.text
    assert "\n" not in refused.text
    assert path.read_bytes() == before
    shown, added = page.add({"entries": entries, writer.WRITE_CONFIRM: True})
    assert added.status_code == 200
    assert added.text == "services added: demo-ledger, sample-audit"
    texts = [p["entry"] for p in shown.json()["entries"]]
    assert path.read_bytes() == before + "".join(texts).encode("utf-8")
    assert "readOnly = false" in texts[0]
    assert kubectl.calls == []


def test_a_batch_proposal_avoids_a_loopback_address_port(tmp_path, kubectl):
    """Fails if a Kubernetes entry's proposed port is a loopback address's port in the same
    batch."""
    path = _services_file(tmp_path)
    entries = [LEDGER | {"address": "http://127.0.0.1:18081"}, INVENTED_A]
    shown = Page(path).preview({"entries": entries})
    assert shown.status_code == 200
    previewed = shown.json()["entries"]
    assert "localPort" not in previewed[0]["values"]
    assert previewed[1]["values"]["localPort"] == 18082
    assert kubectl.calls == []
