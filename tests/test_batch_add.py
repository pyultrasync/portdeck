"""Batch add: several entries previewed and appended together, all or nothing; in-process only."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import writer
from portdeck.proxy import ADD_ENTRIES_INVALID, build_app
from portdeck.registry import Service, load_registry
from portdeck.settings import Settings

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
SERVICES_TOML = (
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
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)
ENTRY = {
    "name": "invented-a",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-a",
    "remotePort": 8080,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
ROUTES = ["/services/preview", "/services/add"]


def _entry(name: str, **changes) -> dict:
    return ENTRY | {"name": name, "target": f"svc/{name}"} | changes


PAIR = [_entry("invented-a"), _entry("invented-b")]


def _app_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str, body=None):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    return client.post(path, headers=headers, json=body)


@pytest.fixture
def services_file(tmp_path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    return path


def _on_client(path: Path, **changes) -> tuple[TestClient, str]:
    settings = Settings(port=9123, registry_path=path, page_add_service=True, **changes)
    client = _app_client(build_app(SERVICES, settings, services_file=path))
    return client, _token(client)


def _names(client: TestClient, token: str) -> list[str]:
    report = client.get("/status", headers={"x-portdeck-token": token}).json()
    return [e["name"] for e in report]


def test_propose_port_takes_the_lowest_unused():
    """Fails if the proposal is not the lowest unused port from 18080, or passes 65535."""
    assert writer.propose_port(set()) == 18080
    assert writer.propose_port({18080, 18081, 18083}) == 18082
    with pytest.raises(writer.AddRefused) as caught:
        writer.propose_port(set(range(18080, 65536)))
    assert caught.value.reason == writer.REFUSED_INVALID


def test_preview_all_proposes_distinct_ports_and_writes_nothing(services_file):
    """Fails if a proposed port repeats a file or batch port, varies, or preview writes."""
    entries = [_entry("invented-a"), _entry("invented-b", localPort=18082), _entry("invented-c")]
    before = services_file.read_bytes()
    shown = writer.preview_all(services_file, entries)
    assert [e["localPort"] for e in shown.entries] == [18083, 18082, 18084]
    assert writer.preview_all(services_file, entries) == shown
    assert services_file.read_bytes() == before


def test_preview_all_on_a_missing_file_is_refused_and_creates_nothing(tmp_path):
    """Fails if a missing services file is previewed against or created."""
    path = tmp_path / "absent.toml"
    with pytest.raises(writer.AddRefused) as caught:
        writer.preview_all(path, PAIR)
    assert caught.value.reason == writer.REFUSED_INVALID
    assert not path.exists()


def test_add_all_appends_every_entry_and_keeps_the_existing(services_file):
    """Fails if add_all appends other than the previewed texts, or changes existing bytes."""
    before = services_file.read_bytes()
    shown = writer.preview_all(services_file, PAIR)
    writer.add_all(services_file, PAIR, shown.proof)
    assert services_file.read_bytes() == before + "".join(shown.texts).encode()
    loaded = load_registry(services_file)
    assert [s.name for s in loaded] == ["demo-orders", "sample-billing", "invented-a", "invented-b"]
    assert all(s.read_only is True for s in loaded[2:])


@pytest.mark.parametrize(
    "second",
    [
        _entry("demo-orders"),
        _entry("invented-a"),
        _entry("invented-b", localPort=18081),
        _entry("invented-b", readOnly=False),
    ],
    ids=["name-in-file", "name-in-batch", "port-in-file", "read-write-unconfirmed"],
)
def test_a_refused_entry_writes_nothing(services_file, second):
    """Fails if one bad entry lets any entry be written, or the refusal does not name it."""
    entries = [_entry("invented-a"), second]
    before = services_file.read_bytes()
    with pytest.raises(writer.AddRefused) as previewed:
        writer.preview_all(services_file, entries)
    with pytest.raises(writer.AddRefused) as added:
        writer.add_all(services_file, entries, "x:y")
    for caught in (previewed, added):
        assert caught.value.reason == writer.REFUSED_INVALID
        assert str(caught.value).startswith("entry 2: ")
    assert services_file.read_bytes() == before


def test_add_all_refuses_a_wrong_proof_or_a_changed_file(services_file):
    """Fails if add_all appends without the batch's proof or after the file changed."""
    shown = writer.preview_all(services_file, PAIR)
    before = services_file.read_bytes()
    with pytest.raises(writer.AddRefused) as wrong:
        writer.add_all(services_file, PAIR, "x:y")
    assert wrong.value.reason == writer.REFUSED_PROOF
    assert services_file.read_bytes() == before
    with services_file.open("a") as file:
        file.write("# edit\n")
    edited = services_file.read_bytes()
    with pytest.raises(writer.AddRefused) as changed:
        writer.add_all(services_file, PAIR, shown.proof)
    assert changed.value.reason == writer.REFUSED_CHANGED
    assert services_file.read_bytes() == edited


def test_batch_preview_route_answers_every_entry(services_file):
    """Fails if the batch preview answers other than the writer's result, or writes."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    response = _post(client, "/services/preview", token, {"entries": PAIR})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    shown = writer.preview_all(services_file, PAIR)
    assert response.json() == {
        "entries": [{"entry": t, "values": v} for t, v in zip(shown.texts, shown.entries)],
        "proof": shown.proof,
    }
    assert services_file.read_bytes() == before


def test_batch_confirm_route_appends_all(services_file):
    """Fails if confirm does not append every previewed entry and serve each at once."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    shown = _post(client, "/services/preview", token, {"entries": PAIR}).json()
    values = [e["values"] for e in shown["entries"]]
    body = {"entries": values, "proof": shown["proof"]}
    response = _post(client, "/services/add", token, body)
    assert (response.status_code, response.text) == (200, "services added: invented-a, invented-b")
    texts = "".join(e["entry"] for e in shown["entries"])
    assert services_file.read_bytes() == before + texts.encode()
    assert _names(client, token) == ["demo-orders", "sample-billing", "invented-a", "invented-b"]


@pytest.mark.parametrize("path", ROUTES)
def test_batch_route_refusal_names_the_entry(services_file, path):
    """Fails if a bad entry is not a 422 naming its position, or anything is written."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    entries = [_entry("invented-a"), _entry("demo-orders")]
    response = _post(client, path, token, {"entries": entries, "proof": "x:y"})
    assert response.status_code == 422
    assert response.text.startswith("refused: invalid: entry 2: ")
    assert services_file.read_bytes() == before


@pytest.mark.parametrize(
    "body",
    [{"entries": []}, {"entries": "x"}, {"entries": [1]}, {"entry": ENTRY, "entries": [ENTRY]}],
)
def test_a_malformed_entries_body_is_refused(services_file, body):
    """Fails if a malformed or ambiguous entries body is not refused on both routes."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    for path in ROUTES:
        response = _post(client, path, token, body)
        assert (response.status_code, response.text) == (
            422, f"refused: invalid: {ADD_ENTRIES_INVALID}"
        )
    assert services_file.read_bytes() == before


def test_a_denied_context_in_a_batch_is_refused(services_file):
    """Fails if a batch holding a denied context is previewed or appended."""
    client, token = _on_client(services_file, context_deny=("invented-ctx-west",))
    before = services_file.read_bytes()
    entries = [_entry("invented-a"), _entry("invented-b", context="invented-ctx-west")]
    for path in ROUTES:
        response = _post(client, path, token, {"entries": entries, "proof": "x:y"})
        assert response.status_code == 403
        assert response.text.startswith("refused: entry 2: context invented-ctx-west")
    assert services_file.read_bytes() == before


def test_a_batch_clash_with_memory_is_appended_but_not_joined(tmp_path):
    """Fails if an entry clashing with a service in memory is refused, or joined twice."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML.split("\n\n")[0] + "\n")
    client, token = _on_client(path)
    before = path.read_bytes()
    entries = [_entry("invented-a", localPort=18090), _entry("sample-billing", localPort=18091)]
    shown = _post(client, "/services/preview", token, {"entries": entries}).json()
    body = {"entries": entries, "proof": shown["proof"]}
    response = _post(client, "/services/add", token, body)
    assert (response.status_code, response.text) == (
        200,
        "services added: invented-a, sample-billing; served from the next start: sample-billing",
    )
    texts = "".join(e["entry"] for e in shown["entries"])
    assert path.read_bytes() == before + texts.encode()
    assert _names(client, token) == ["demo-orders", "sample-billing", "invented-a"]
    assert client.get("/").text.count('<td data-col="service" title="sample-billing">sample-billing</td>') == 1


@pytest.mark.parametrize("path", ROUTES)
def test_the_request_checks_come_first_for_a_batch(services_file, path):
    """Fails if an untokened batch request reaches the writer."""
    client, _ = _on_client(services_file)
    before = services_file.read_bytes()
    response = client.post(path, headers={"x-portdeck-request": "1"}, json={"entries": PAIR})
    assert response.status_code == 403
    assert services_file.read_bytes() == before
