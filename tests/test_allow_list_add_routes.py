"""The allow-list preview and apply routes of one running `up`, in-process only."""

import hashlib
import os

import pytest
from starlette.testclient import TestClient

from portdeck import cli, settings_rewrite
from portdeck.forward import REASON_CONTEXTS_FAILED
from portdeck.proxy import (
    CONTEXT_APPLY_PATH,
    CONTEXT_BODY_INVALID,
    CONTEXT_PREVIEW_PATH,
    CONTEXT_UNKNOWN,
    DISCOVERY_DENIED,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
)

EAST = "invented-ctx-east"
WEST = "invented-ctx-west"
NORTH = "invented-ctx-north"
COMMA = "invented-ctx-a,invented-ctx-b"
KEY = "PORTDECK_DISCOVERY_CONTEXTS"
DENY_WEST = "PORTDECK_CONTEXT_DENY=*-west\n"
HEAD = "# invented settings\n\n"
TAIL = "PORTDECK_CONTEXT_DENY=*-prod  # kept as it is\n"
OLD = f"{KEY}={EAST}"
NEW = f"{KEY}={EAST},{WEST}"
TEXT = f"{HEAD}{OLD}\n{TAIL}"

both_routes = pytest.mark.parametrize(
    "path", [CONTEXT_PREVIEW_PATH, CONTEXT_APPLY_PATH], ids=["preview", "apply"]
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Dashboard:
    """One running `up` app, its settings file and a client holding the page's token."""

    def __init__(self, app, path, kubectl):
        self.client = TestClient(
            app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
        )
        self.path = path
        self.kubectl = kubectl
        page = self.client.get("/").text
        token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
        self.headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}

    def files(self) -> dict[str, bytes]:
        """Every file beside the settings file, itself and any saved copy included."""
        return {p.name: p.read_bytes() for p in self.path.parent.iterdir() if p.is_file()}

    def ask(self, path: str, name: str, listed=(EAST, WEST, NORTH), **more):
        """Posts one name while kubectl lists `listed`."""
        self.kubectl.respond("get-contexts", (list(listed), 0))
        body = {"context": name, **more}
        return self.client.post(path, headers=self.headers, json=body)

    def preview(self, name: str, **more) -> dict:
        answer = self.ask(CONTEXT_PREVIEW_PATH, name, **more)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def apply(self, name: str, proof: str) -> dict:
        answer = self.ask(CONTEXT_APPLY_PATH, name, proof=proof)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def discover(self, context: str):
        params = {"context": context, "namespace": "demo"}
        return self.client.get(DISCOVERY_PATH, params=params, headers=self.headers)


def _refused(answer, status: int, line: str | None = None) -> None:
    """The answer is a refusal of one plain-text line, `line` when given."""
    assert answer.status_code == status, answer.text
    assert answer.headers["content-type"].startswith("text/plain")
    assert answer.text.startswith("refused: ") or answer.text == line
    assert len(answer.text.splitlines()) == 1
    if line is not None:
        assert answer.text == line


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    """Clears the portdeck environment and records each app handed to the server runner."""
    for key in [key for key in os.environ if key.startswith("PORTDECK_")]:
        monkeypatch.delenv(key)
    registry = tmp_path / "services.toml"
    registry.write_text("", encoding="utf-8")
    monkeypatch.setenv("PORTDECK_REGISTRY", str(registry))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    apps = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: apps.append(app))
    return apps


def _run(command: str) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    assert caught.value.code == 0


@pytest.fixture
def launch(recorded, user_settings, kubectl):
    """Starts `up` once on the given settings file text and returns its dashboard."""

    def start(text: str = TEXT) -> Dashboard:
        user_settings.write_text(text, encoding="utf-8")
        _run("up")
        (app,) = recorded
        return Dashboard(app, user_settings, kubectl)

    return start


def test_preview_answers_the_change_and_writes_nothing(launch):
    """Fails if the preview's lines or proof are not the exact change, or it writes."""
    dashboard = launch()
    before = dashboard.files()
    assert dashboard.preview(WEST) == {
        "context": WEST,
        "old": OLD,
        "new": NEW,
        "note": None,
        "proof": f"{_sha(TEXT)}:{_sha(TEXT.replace(OLD, NEW))}",
        "changes": True,
    }
    assert dashboard.files() == before


def test_apply_writes_the_previewed_line_and_takes_effect(launch, kubectl):
    """Fails if apply changes another byte, saves no copy, or needs a restart."""
    dashboard = launch()
    before = dashboard.files()
    _refused(dashboard.discover(WEST), 403, DISCOVERY_NOT_ALLOWED)
    shown = dashboard.preview(WEST)
    done = dashboard.apply(WEST, shown["proof"])
    saved = done.pop("saved")
    assert done == {"context": WEST, "old": OLD, "new": shown["new"], "note": None, "written": True}
    assert saved.startswith(f"{dashboard.path.name}.") and saved.endswith(".bak")
    changed = TEXT.replace(OLD, NEW).encode()
    assert dashboard.files() == {**before, dashboard.path.name: changed, saved: TEXT.encode()}
    kubectl.respond("services", (["service/demo-orders"], 0))
    assert dashboard.discover(WEST).status_code == 200


@pytest.mark.parametrize(
    "spoil",
    [
        pytest.param(lambda proof, other: {}, id="missing"),
        pytest.param(lambda proof, other: {"proof": None}, id="null"),
        pytest.param(lambda proof, other: {"proof": [proof]}, id="list"),
        pytest.param(lambda proof, other: {"proof": ""}, id="blank"),
        pytest.param(lambda proof, other: {"proof": proof.partition(":")[0]}, id="half"),
        pytest.param(lambda proof, other: {"proof": f"{proof}0"}, id="wrong"),
        pytest.param(lambda proof, other: {"proof": other}, id="other-name"),
    ],
)
def test_apply_needs_the_matching_proof(launch, spoil):
    """Fails if apply writes without the proof of this very change."""
    dashboard = launch()
    before = dashboard.files()
    sent = spoil(dashboard.preview(WEST)["proof"], dashboard.preview(NORTH)["proof"])
    answer = dashboard.ask(CONTEXT_APPLY_PATH, WEST, **sent)
    _refused(answer, 409)
    assert answer.text.startswith("refused: proof: ")
    assert dashboard.files() == before


def test_a_proof_older_than_a_file_edit_is_refused(launch):
    """Fails if apply writes over an edit made since the preview."""
    dashboard = launch()
    proof = dashboard.preview(WEST)["proof"]
    dashboard.path.write_text(TEXT + "# edited\n", encoding="utf-8")
    before = dashboard.files()
    answer = dashboard.ask(CONTEXT_APPLY_PATH, WEST, proof=proof)
    _refused(answer, 409)
    assert answer.text.startswith("refused: changed: ")
    assert dashboard.files() == before


@both_routes
@pytest.mark.parametrize(
    ("at_launch", "later"),
    [(DENY_WEST + OLD + "\n", OLD + "\n"), (OLD + "\n", DENY_WEST + OLD + "\n")],
    ids=["denied-at-launch", "denied-since"],
)
def test_a_denied_context_is_refused_before_kubectl(launch, kubectl, path, at_launch, later):
    """Fails if either deny list, the one in force or the file's, is skipped or asked late."""
    dashboard = launch(at_launch)
    dashboard.path.write_text(later, encoding="utf-8")
    before, calls = dashboard.files(), list(kubectl.calls)
    proof = settings_rewrite.plan_context(WEST).proof
    _refused(dashboard.ask(path, WEST, proof=proof), 403, DISCOVERY_DENIED)
    assert kubectl.calls == calls
    assert dashboard.files() == before


@both_routes
@pytest.mark.parametrize("name", [WEST, EAST.upper(), "invented-ctx", "invented-ctx-*"])
def test_a_name_kubectl_does_not_list_is_refused(launch, path, name):
    """Fails if a name is matched other than exactly, or apply trusts the preview's listing."""
    dashboard = launch()
    before = dashboard.files()
    proof = dashboard.preview(name, listed=[name])["proof"]
    answer = dashboard.ask(path, name, listed=[EAST, NORTH], proof=proof)
    _refused(answer, 404, CONTEXT_UNKNOWN)
    assert dashboard.files() == before


@both_routes
def test_an_unreadable_names_listing_is_refused(launch, kubectl, path):
    """Fails if a failed listing lets a name through or its kubectl text out."""
    dashboard = launch()
    before = dashboard.files()
    body = {"context": WEST, "proof": dashboard.preview(WEST)["proof"]}
    kubectl.respond("get-contexts", (["error: invented kubectl text"], 1))
    answer = dashboard.client.post(path, headers=dashboard.headers, json=body)
    _refused(answer, 502, REASON_CONTEXTS_FAILED)
    assert dashboard.files() == before


@both_routes
@pytest.mark.parametrize(
    "changed",
    [{"x-portdeck-token": None}, {"x-portdeck-token": "wrong"}, {"x-portdeck-request": None}],
    ids=["no-token", "wrong-token", "no-request-header"],
)
def test_the_request_checks_come_first(launch, kubectl, path, changed):
    """Fails if either route answers a request a proxied call would refuse."""
    dashboard = launch()
    proof = dashboard.preview(WEST)["proof"]
    before, calls = dashboard.files(), list(kubectl.calls)
    merged = {**dashboard.headers, **changed}
    dashboard.headers = {key: value for key, value in merged.items() if value is not None}
    _refused(dashboard.ask(path, WEST, proof=proof), 403)
    assert kubectl.calls == calls
    assert dashboard.files() == before


@pytest.mark.parametrize(
    ("text", "old", "after"),
    [
        (HEAD, None, f"{HEAD}{KEY}={WEST}\n"),
        (f"{KEY}=\n{TAIL}", f"{KEY}=", f"{KEY}={WEST}\n{TAIL}"),
    ],
    ids=["absent", "blank"],
)
def test_the_first_name_makes_a_list_of_one(launch, text, old, after):
    """Fails if an unset or blank list gains anything but the one name."""
    dashboard = launch(text)
    shown = dashboard.preview(WEST)
    assert (shown["old"], shown["new"]) == (old, f"{KEY}={WEST}")
    assert dashboard.apply(WEST, shown["proof"])["written"] is True
    assert dashboard.path.read_text(encoding="utf-8") == after


def test_a_listed_name_changes_nothing(launch):
    """Fails if a name already on the list rewrites its line or saves a copy."""
    line = f"{KEY} = {EAST}, {WEST}  # spaced"
    dashboard = launch(f"{line}\n")
    before = dashboard.files()
    shown = dashboard.preview(WEST)
    assert (shown["old"], shown["new"], shown["changes"]) == (line, line, False)
    done = dashboard.apply(WEST, shown["proof"])
    assert (done["written"], done["saved"]) == (False, None)
    assert dashboard.files() == before


@both_routes
def test_a_name_holding_a_comma_is_refused(launch, path):
    """Fails if one name kubectl lists could become two on the allow list."""
    dashboard = launch()
    before = dashboard.files()
    proof = f"{_sha(TEXT)}:{_sha(TEXT.replace(OLD, f'{OLD},{COMMA}'))}"
    _refused(dashboard.ask(path, COMMA, listed=[COMMA], proof=proof), 422)
    assert dashboard.files() == before


@pytest.mark.parametrize("folder", [None, TAIL, "not a pair\n"], ids=["none", "valid", "broken"])
def test_apply_creates_a_missing_settings_file(launch, tmp_path, monkeypatch, folder):
    """Fails if a folder .env, valid or broken, refuses or changes creating the missing file, or
    a copy is named."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    if folder is not None:
        (work / ".env").write_text(folder, encoding="utf-8")
    dashboard = launch()
    dashboard.path.unlink()
    before = dashboard.files()
    shown = dashboard.preview(WEST)
    done = dashboard.apply(WEST, shown["proof"])
    assert (done["old"], done["written"], done["saved"]) == (None, True, None)
    assert shown["note"] is None
    assert done["note"] is None
    assert dashboard.files() == {**before, dashboard.path.name: f"{KEY}={WEST}\n".encode()}


def test_an_environment_list_is_named_and_never_copied(launch, monkeypatch):
    """Fails if a winning environment list goes unsaid, or its names reach the file."""
    monkeypatch.setenv(KEY, NORTH)
    dashboard = launch()
    note = cli.SET_OVERRIDDEN.format(key=KEY)
    shown = dashboard.preview(WEST)
    assert (shown["note"], shown["new"]) == (note, NEW)
    assert dashboard.apply(WEST, shown["proof"])["note"] == note


@both_routes
@pytest.mark.parametrize(
    "content", ["", "{", "[]", "{}", '{"context": 1}', f'{{"context": ["{WEST}"]}}']
)
def test_a_malformed_body_is_refused(launch, kubectl, path, content):
    """Fails if a body without one context string gets past the parse."""
    dashboard = launch()
    before, calls = dashboard.files(), list(kubectl.calls)
    answer = dashboard.client.post(path, headers=dashboard.headers, content=content)
    _refused(answer, 422, CONTEXT_BODY_INVALID)
    assert kubectl.calls == calls
    assert dashboard.files() == before


def test_up_serves_both_routes_and_serve_neither(recorded):
    """Fails if `up` needs a discovery setting to serve the routes, or `serve` has one."""
    _run("up")
    _run("serve")
    added = {CONTEXT_PREVIEW_PATH, CONTEXT_APPLY_PATH}
    up, serve = ({route.path for route in app.routes} for app in recorded)
    assert added <= up
    assert not added & serve
