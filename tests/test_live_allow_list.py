"""The discovery allow list read again from the settings file by one running `up`, in-process only."""

import os
import re

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import list_argv
from portdeck.proxy import (
    CONTEXTS_PATH,
    DISCOVERY_DENIED,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
    LISTED_PROBE_PATH,
    NAMESPACES_PATH,
    ONE_PRESS_PATH,
)
from portdeck.settings import current_discovery_contexts

EAST = "invented-ctx-east"
WEST = "invented-ctx-west"
NAMESPACE = "demo"
NAME = "demo-orders"
KEY = "PORTDECK_DISCOVERY_CONTEXTS"
ABSENT = "# no list here\n"


def _names(*contexts: str) -> str:
    return f"{KEY}={','.join(contexts)}\n"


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
        self.headers = {"x-portdeck-token": token}

    def write(self, text: str) -> None:
        self.path.write_text(text, encoding="utf-8")

    def get(self, path: str, **params):
        return self.client.get(path, params=params, headers=self.headers)

    def post(self, path: str, **sent):
        return self.client.post(path, headers={**self.headers, "x-portdeck-request": "1"}, **sent)

    def services(self, context: str):
        return self.get(DISCOVERY_PATH, context=context, namespace=NAMESPACE)

    def assert_listed(self, context: str) -> None:
        """The context's services are listed, and the names listing is the first new kubectl call."""
        before = len(self.kubectl.calls)
        self.kubectl.respond("services", ([f"service/{NAME}"], 0))
        answer = self.services(context)
        assert answer.status_code == 200
        assert [entry["name"] for entry in answer.json()] == [NAME]
        assert self.kubectl.calls[before] == list_argv(context, NAMESPACE)

    def assert_refused(self, context: str, line: str = DISCOVERY_NOT_ALLOWED) -> None:
        """The context's listing is refused with `line` and no new kubectl call."""
        before = list(self.kubectl.calls)
        answer = self.services(context)
        assert (answer.status_code, answer.text) == (403, line)
        assert self.kubectl.calls == before

    def options(self) -> set[str]:
        """The invented contexts a reloaded page offers."""
        offered = re.findall(r'<option value="([^"]*)"', self.client.get("/").text)
        return set(offered) & {EAST, WEST}

    def marks(self) -> dict[str, str]:
        self.kubectl.respond("get-contexts", ([EAST, WEST], 0))
        answer = self.get(CONTEXTS_PATH)
        assert answer.status_code == 200
        return {entry["name"]: entry["mark"] for entry in answer.json()}


@pytest.fixture
def launch(tmp_path, monkeypatch, user_settings, kubectl):
    """Starts `up` once on the given settings file text and returns its dashboard."""
    for key in [key for key in os.environ if key.startswith("PORTDECK_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))

    def start(text: str) -> Dashboard:
        user_settings.write_text(text, encoding="utf-8")
        with pytest.raises(SystemExit) as caught:
            cli.main(["up"])
        assert caught.value.code == 0
        (app,) = recorded
        return Dashboard(app, user_settings, kubectl)

    return start


@pytest.mark.parametrize("text", [_names(EAST), _names(), ABSENT], ids=["other", "blank", "absent"])
def test_an_added_context_is_listed_without_a_restart(launch, kubectl, text):
    """Fails if a context added to the file stays refused, or was reached before it was added."""
    dashboard = launch(text)
    dashboard.assert_refused(WEST)
    assert kubectl.calls == []
    dashboard.write(_names(EAST, WEST))
    dashboard.assert_listed(WEST)
    assert kubectl.calls[0] == list_argv(WEST, NAMESPACE)


@pytest.mark.parametrize("text", [_names(WEST), _names(), ABSENT], ids=["other", "blank", "absent"])
def test_a_removed_context_is_refused_on_every_route(launch, kubectl, text):
    """Fails if any discovery route still reaches a context the file no longer names."""
    dashboard = launch(_names(EAST))
    dashboard.assert_listed(EAST)
    dashboard.write(text)
    before = list(kubectl.calls)
    item = {"context": EAST, "namespace": NAMESPACE, "service": NAME}
    answers = {
        "services": dashboard.services(EAST),
        "namespaces": dashboard.get(NAMESPACES_PATH, context=EAST),
        "probe": dashboard.post(LISTED_PROBE_PATH, params=item),
        "add": dashboard.post(
            ONE_PRESS_PATH, json={"selected": [item], "environment": "dev", "read": ""}
        ),
    }
    assert {route: (a.status_code, a.text) for route, a in answers.items()} == dict.fromkeys(
        answers, (403, DISCOVERY_NOT_ALLOWED)
    )
    assert kubectl.calls == before


def test_a_denied_context_added_to_the_file_is_still_refused(launch, kubectl):
    """Fails if adding a context to the list lets it past the deny list."""
    deny = "PORTDECK_CONTEXT_DENY=*-west\n"
    dashboard = launch(deny + _names(EAST))
    dashboard.assert_refused(WEST)
    dashboard.write(deny + _names(EAST, WEST))
    dashboard.assert_refused(WEST, DISCOVERY_DENIED)
    assert kubectl.calls == []


def _directory(path) -> None:
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize(
    "spoil",
    [
        pytest.param(lambda path: path.unlink(), id="missing"),
        pytest.param(_directory, id="directory"),
        pytest.param(
            lambda path: path.write_bytes(_names(EAST).encode() + b"\xff\xfe\n"), id="not-utf-8"
        ),
        pytest.param(
            lambda path: path.write_text(_names(EAST) + "not a setting\n", encoding="utf-8"),
            id="not-key-value",
        ),
        pytest.param(
            lambda path: path.write_text(_names(EAST, "", WEST), encoding="utf-8"),
            id="empty-name",
        ),
    ],
)
def test_an_unreadable_file_keeps_the_list_last_in_force(launch, spoil):
    """Fails if a spoiled file empties the list, or restores the one read at launch."""
    dashboard = launch(_names(EAST))
    dashboard.write(_names(WEST))
    dashboard.assert_listed(WEST)
    spoil(dashboard.path)
    dashboard.assert_listed(WEST)
    dashboard.assert_refused(EAST)


def test_the_page_and_the_marks_follow_the_file_both_ways(launch):
    """Fails if a reloaded page or a context mark keeps an older list."""
    dashboard = launch(_names(EAST))
    assert dashboard.options() == {EAST}
    assert dashboard.marks() == {EAST: "allowed", WEST: "neither"}
    dashboard.write(_names(EAST, WEST))
    assert dashboard.options() == {EAST, WEST}
    assert dashboard.marks() == {EAST: "allowed", WEST: "allowed"}
    dashboard.write(_names(WEST))
    assert dashboard.options() == {WEST}
    assert dashboard.marks() == {EAST: "neither", WEST: "allowed"}


def test_a_page_without_forward_controls_offers_an_added_context(launch, monkeypatch):
    """Fails if the page made at launch is served again when PORTDECK_PAGE_FORWARD is off."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    dashboard = launch(_names(EAST))
    assert dashboard.options() == {EAST}
    dashboard.write(_names(EAST, WEST))
    assert dashboard.options() == {EAST, WEST}


@pytest.mark.parametrize(("value", "expected"), [(WEST, (WEST,)), ("", (EAST,)), ("  ", (EAST,))])
def test_only_a_non_blank_environment_value_wins(user_settings, value, expected):
    """Fails if the environment loses to the file, or a blank value cancels the file's."""
    user_settings.write_text(_names(EAST), encoding="utf-8")
    assert current_discovery_contexts({KEY: value}, ()) == expected
