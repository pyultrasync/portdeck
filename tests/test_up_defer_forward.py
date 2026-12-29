"""PORTDECK_UP_DEFER_FORWARD, through the one kubectl fake in tests/conftest.py."""

import threading
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import REASON_NOT_STARTED, STATUS_NOT_STARTED
from portdeck.settings import SWITCH_OFF, SWITCH_ON, SettingsError, load_settings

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
FORWARDING = "Forwarding from 127.0.0.1:18080 -> 8080"
DESIGN = Path(__file__).resolve().parent.parent / "docs" / "DESIGN.md"


def _app_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str, **extra: str):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"} | extra
    return client.post(path, headers=headers)


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Writes the invented services file and replaces the server runner with a recorder."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    monkeypatch.delenv("PORTDECK_UP_DEFER_FORWARD", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


@pytest.mark.parametrize(
    "env", [{}, {"PORTDECK_UP_DEFER_FORWARD": ""}, {"PORTDECK_UP_DEFER_FORWARD": " "}]
)
def test_absent_or_blank_is_on(env):
    """Fails if an absent or blank PORTDECK_UP_DEFER_FORWARD does not defer the forwards."""
    assert load_settings(env).up_defer_forward is True


@pytest.mark.parametrize("raw", [None, "", " "])
def test_blank_is_off_when_page_forward_is_off(raw):
    """Fails if a blank PORTDECK_UP_DEFER_FORWARD defers the forwards with page forward off."""
    env = {"PORTDECK_PAGE_FORWARD": "0"}
    if raw is not None:
        env["PORTDECK_UP_DEFER_FORWARD"] = raw
    assert load_settings(env).up_defer_forward is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(word, True) for word in SWITCH_ON]
    + [(word.upper(), True) for word in SWITCH_ON]
    + [(word, False) for word in SWITCH_OFF]
    + [(word.upper(), False) for word in SWITCH_OFF],
)
def test_switch_words(raw, expected):
    """Fails if a SWITCH_ON word, in any case, is not on or a SWITCH_OFF word is not off."""
    assert load_settings({"PORTDECK_UP_DEFER_FORWARD": raw}).up_defer_forward is expected


def test_a_bad_value_raises_one_line():
    """Fails if an unknown PORTDECK_UP_DEFER_FORWARD value is accepted or its error spans lines."""
    with pytest.raises(SettingsError, match=r"^PORTDECK_UP_DEFER_FORWARD") as caught:
        load_settings({"PORTDECK_UP_DEFER_FORWARD": "maybe"})
    assert "\n" not in str(caught.value)


def test_deferred_up_starts_nothing_until_the_page_starts_one(runs, kubectl, monkeypatch, capsys):
    """Fails if a deferred up starts a forward at launch or the page cannot start one."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        assert kubectl.calls == []
        client = _app_client(app)
        token = _token(client)
        statuses = client.get("/status", headers={"x-portdeck-token": token}).json()
        assert statuses == [
            {"name": n, "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED}
            for n in ("demo-orders", "sample-billing")
        ]
        kubectl.respond_live("svc/demo-orders", [FORWARDING])
        assert _post(client, "/forward/demo-orders/start", token).status_code == 202
        assert kubectl.idle.acquire(timeout=5)
        assert [argv[-2] for argv in kubectl.calls] == ["svc/demo-orders"]
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert kubectl.processes[0].signals == ["terminate"]
    assert capsys.readouterr().err.endswith("portdeck: up stopped\n")


def test_deferred_up_without_page_forward_refuses_before_anything(
    runs, kubectl, port_check, monkeypatch, capsys, tmp_path
):
    """Fails if a deferred up without page forward does anything before refusing with exit 2."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    assert _run("up") == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"portdeck: {cli.DEFER_NEEDS_PAGE_FORWARD}\n"
    assert runs == []
    assert kubectl.calls == []
    assert port_check.asked == []
    assert not (tmp_path / ".services.toml.claim").exists()


@pytest.mark.parametrize("value", ["0", "off"])
def test_setting_off_up_starts_every_forward_at_launch(runs, kubectl, monkeypatch, value):
    """Fails if up with the setting off does not start every forward at launch."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", value)

    def runner(app, host, port):
        _join_worker()
        assert sorted(argv[-2] for argv in kubectl.calls) == [
            "svc/demo-orders",
            "svc/sample-billing",
        ]
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0


@pytest.mark.parametrize("command", ["settings", "services", "serve", "forward"])
def test_no_other_command_reacts(runs, kubectl, monkeypatch, capsys, command):
    """Fails if a command other than up reads or refuses PORTDECK_UP_DEFER_FORWARD."""
    seen = []
    for value in ("0", "1"):
        monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", value)
        kubectl.calls.clear()
        runs.clear()
        code = _run(command)
        out = capsys.readouterr().out
        if command == "settings":
            out = "".join(
                line
                for line in out.splitlines(keepends=True)
                if not line.startswith("up defer forward: ")
            )
        seen.append((code, out, sorted(argv[-2] for argv in kubectl.calls), len(runs)))
    assert seen[0] == seen[1]
    if command == "forward":
        assert seen[0][2] == ["svc/demo-orders", "svc/sample-billing"]
    if command == "serve":
        assert seen[0][3] == 1 and seen[0][2] == []


def test_design_records_the_setting():
    """Fails if docs/DESIGN.md does not record the setting, its default and its refusal."""
    text = " ".join(DESIGN.read_text().split())
    assert "`PORTDECK_UP_DEFER_FORWARD`" in text
    assert "on when absent or blank and `PORTDECK_PAGE_FORWARD` is on" in text
    assert "needs `PORTDECK_PAGE_FORWARD` on" in text
    assert "No other command reads or refuses the setting." in text


@pytest.mark.parametrize("value", [None, ""])
def test_blank_up_serves_the_page_and_starts_no_forward(runs, kubectl, monkeypatch, value):
    """Fails if up with a blank setting and page forward on starts a forward at launch."""
    if value is None:
        monkeypatch.delenv("PORTDECK_UP_DEFER_FORWARD", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", value)

    def runner(app, host, port):
        _join_worker()
        assert kubectl.calls == []
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0


@pytest.mark.parametrize("value", [None, "1"])
def test_deferred_up_starts_only_the_named_services(runs, kubectl, monkeypatch, value):
    """Fails if a deferred up does not start exactly the services named on its command line."""
    if value is None:
        monkeypatch.delenv("PORTDECK_UP_DEFER_FORWARD", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", value)

    def runner(app, host, port):
        _join_worker()
        assert [argv[-2] for argv in kubectl.calls] == ["svc/sample-billing"]
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up", "sample-billing"])
    assert caught.value.code == 0


@pytest.mark.parametrize("value", [None, ""])
def test_blank_up_without_page_forward_starts_every_forward(
    runs, kubectl, monkeypatch, capsys, value
):
    """Fails if a blank setting with page forward off refuses or skips a forward at launch."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    if value is None:
        monkeypatch.delenv("PORTDECK_UP_DEFER_FORWARD", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", value)

    def runner(app, host, port):
        _join_worker()
        assert sorted(argv[-2] for argv in kubectl.calls) == [
            "svc/demo-orders",
            "svc/sample-billing",
        ]
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert cli.DEFER_NEEDS_PAGE_FORWARD not in capsys.readouterr().err


def test_up_help_matches_what_a_plain_up_starts(runs, kubectl, monkeypatch, capsys):
    """Fails if a plain up starts a forward at launch, or either up help stops saying it starts
    none."""

    def runner(app, host, port):
        _join_worker()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert kubectl.calls == []
    capsys.readouterr()
    shown = {}
    for argv in (["--help"], ["up", "--help"]):
        with pytest.raises(SystemExit) as caught:
            cli.main(argv)
        assert caught.value.code == 0
        # Every whitespace character goes, so help wrapping cannot split a phrase.
        shown[argv[0]] = "".join(capsys.readouterr().out.split())
    for text in shown.values():
        assert "bydefaultnoforwardisstartedatlaunch,andeachoneisstartedfromthepage" in text
        assert "everyport-forward" not in text
    assert "starttheseregisteredservices'forwardsatlaunch(default:none)" in shown["up"]
    assert "default:everyone" not in shown["up"]
