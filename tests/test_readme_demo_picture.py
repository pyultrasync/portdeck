"""scripts/readme_demo_picture.py: the demo it stages, the picture's size, the isolation of what
it starts, and its clean-up. No browser, stand-in API or `portdeck up` is started here; the real
picture is a maintainer's check."""

import importlib.util
import json
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import urlsplit

import pytest

from portdeck import settings
from portdeck.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
ADDRESS = "http://127.0.0.1:9100"

_spec = importlib.util.spec_from_file_location(
    "readme_demo_picture", ROOT / "scripts" / "readme_demo_picture.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


def test_the_staged_services_are_the_declared_ones_on_loopback(tmp_path):
    """Fails if a staged service differs from DEMO or is not on loopback."""
    cwd = script.place(tmp_path, script.demo_files())["cwd"]
    services = load_registry(cwd / "services.toml")
    assert len(services) in (2, 3)
    assert [service.name for service in services] == list(script.DEMO)
    for service in services:
        url = urlsplit(service.address)
        assert (url.hostname, url.port) == ("127.0.0.1", script.DEMO[service.name][0])


def test_every_described_endpoint_has_a_staged_answer(tmp_path):
    """Fails if a described endpoint is not a GET or has no matching file to answer it."""
    cwd = script.place(tmp_path, script.demo_files())["cwd"]
    for service in load_registry(cwd / "services.toml"):
        folder = cwd / service.name
        document = json.loads((folder / service.openapi_path[1:]).read_text(encoding="utf-8"))
        paths = document["paths"]
        assert len(paths) > 1
        for path, methods in paths.items():
            assert list(methods) == ["get"]
            answer = json.loads((folder / path[1:]).read_text(encoding="utf-8"))
            assert answer == script.DEMO[service.name][1][path][1]


def test_the_callers_settings_do_not_reach_the_children(tmp_path, monkeypatch):
    """Fails if a child reads the caller's environment, home or working directory."""
    services = f'[[services]]\nname = "demo-decoy"\naddress = "{ADDRESS}"\nenvironment = "demo"\n'
    lines = "PORTDECK_PORT=9999\nPORTDECK_DISCOVERY_CONTEXTS=decoy\n"
    home = tmp_path / "caller-home"
    config = home / ".config" / "portdeck"
    cwd = tmp_path / "caller-cwd"
    config.mkdir(parents=True)
    cwd.mkdir()
    (config / "settings.env").write_text(lines)
    (config / "services.toml").write_text(services)
    (cwd / ".env").write_text(lines)
    (cwd / "services.toml").write_text(services)
    for name, value in {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "KUBECONFIG": str(home / "decoy-kubeconfig"),
        "PORTDECK_REGISTRY": str(config / "services.toml"),
        "PORTDECK_PORT": "9999",
        "PORTDECK_DISCOVERY_CONTEXTS": "decoy",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(cwd)

    base = tmp_path / "base"
    base.mkdir()
    where = script.place(base, script.demo_files())
    assert set(where["env"]) == {"HOME", "PATH", "PYTHONPATH", "PORTDECK_REGISTRY"}
    assert Path(where["env"]["HOME"]).is_relative_to(base)
    assert where["cwd"].is_relative_to(where["env"]["HOME"])

    done = {}
    for command in ("settings", "services"):
        done[command] = subprocess.run(
            [*script.PORTDECK, command],
            **where,
            capture_output=True,
            text=True,
            timeout=50,
            check=False,
        )
        assert done[command].returncode == 0, done[command].stderr
        assert "decoy" not in done[command].stdout + done[command].stderr
    assert {
        "port: 8790",
        "registry path: services.toml",
        "discovery contexts: (none)",
    } <= set(done["settings"].stdout.splitlines())
    assert settings.NO_FILE_LINE in done["settings"].stderr
    _, *rows = done["services"].stdout.splitlines()
    assert [row.split("\t")[0] for row in rows] == list(script.DEMO)


def test_without_playwright_the_failure_says_how_to_install_it(monkeypatch):
    """Fails if a missing Playwright gives anything but the install commands."""
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(script.Failure) as caught:
        script.take(ADDRESS)
    assert str(caught.value) == script.INSTALL_HINT


def test_the_one_picture_takes_its_size_from_the_declaration(monkeypatch):
    """Fails if the window or the clip has a size of its own, or a second picture is taken."""
    size = {"width": 700, "height": 900}
    monkeypatch.setattr(script, "PICTURE_SIZE", size)
    api = MagicMock(Error=RuntimeError)
    monkeypatch.setitem(sys.modules, "playwright", MagicMock(sync_api=api))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)
    driver = api.sync_playwright.return_value.__enter__.return_value
    new_page = driver.chromium.launch.return_value.new_page
    tab = new_page.return_value
    tab.locator.return_value.evaluate.return_value = 300
    assert script.take(ADDRESS) is tab.screenshot.return_value
    new_page.assert_called_once_with(viewport=size)
    tab.set_viewport_size.assert_called_once_with({"width": 700, "height": 600})
    tab.screenshot.assert_called_once_with(full_page=True, clip={"x": 0, "y": 0, **size})


def test_an_error_in_the_body_stops_the_child(tmp_path, port_check):
    """Fails if a child outlives an error raised while it runs."""
    port_check.answering.add(ADDRESS)
    argv = [sys.executable, "-c", "import time; time.sleep(60)"]
    with (
        pytest.raises(ZeroDivisionError),
        script.running(argv, {"cwd": tmp_path}, ADDRESS) as process,
    ):
        assert process.poll() is None
        raise ZeroDivisionError
    assert process.poll() is not None


def test_a_child_that_ends_early_shows_its_output(tmp_path):
    """Fails if a child that ends before answering is waited for or its output is lost."""
    # Joined at run time, so the word is in the child's output but not in its command.
    argv = [sys.executable, "-c", "print('go' + 'ne')"]
    with (
        pytest.raises(script.Failure, match="gone"),
        script.running(argv, {"cwd": tmp_path}, ADDRESS),
    ):
        pytest.fail("the body ran")


@pytest.mark.parametrize("port", [*(port for port, _ in script.DEMO.values()), 8790])
def test_a_held_port_fails_before_anything_starts(tmp_path, monkeypatch, port_check, port):
    """Fails if a held port is not named, or a process is started despite it."""
    started = []
    monkeypatch.setattr(script, "running", lambda *args: started.append(args))
    port_check.taken.add(port)
    with pytest.raises(script.Failure, match=rf"\b{port}\b"):
        script.demo_picture(tmp_path)
    assert started == []


@pytest.fixture
def run(tmp_path, monkeypatch):
    """main() made safe to call: `started` and `stopped` record each child it would run; the
    child whose address is `silent` fails to start."""

    record = SimpleNamespace(
        started=[], stopped=[], picture=tmp_path / "picture.png", temp=tmp_path / "temp", silent=None
    )

    @contextmanager
    def running(argv, where, address):
        record.started.append((list(argv), where))
        try:
            if address == record.silent:
                raise script.Failure("no picture")
            yield
        finally:
            assert not record.picture.exists()
            record.stopped.append(list(argv))

    record.temp.mkdir()
    monkeypatch.setattr(script, "running", running)
    monkeypatch.setattr(script, "PICTURE", record.picture)
    monkeypatch.setattr(tempfile, "tempdir", str(record.temp))
    return record


def test_main_writes_the_picture_after_every_child_stops(run, monkeypatch):
    """Fails if a child differs, the picture is not written last or the folder is left."""
    monkeypatch.setattr(script, "take", lambda *args: b"png")
    assert script.main() == 0
    argvs = [argv for argv, _ in run.started]
    stand_ins = [
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", name]
        for name, (port, _) in script.DEMO.items()
    ]
    assert argvs == [*stand_ins, [*script.PORTDECK, "up"]]
    assert all(where == run.started[0][1] for _, where in run.started)
    assert run.stopped == argvs[::-1]
    assert run.picture.read_bytes() == b"png"
    assert list(run.temp.iterdir()) == []


@pytest.mark.parametrize(
    ("silent", "children"),
    [(None, 4), ("http://127.0.0.1:9101", 2), ("http://127.0.0.1:8790/", 4)],
)
def test_main_leaves_nothing_behind_when_a_step_fails(run, monkeypatch, capsys, silent, children):
    """Fails if a failed run reports success, writes a picture or leaves a child or its folder."""

    def take(*args):
        raise script.Failure("no picture")

    run.silent = silent
    monkeypatch.setattr(script, "take", take)
    assert script.main() == 1
    assert capsys.readouterr().err == "readme_demo_picture: no picture\n"
    assert len(run.started) == children
    assert run.stopped == [argv for argv, _ in run.started][::-1]
    assert not run.picture.exists()
    assert list(run.temp.iterdir()) == []
