"""`portdeck up` with service names starts only those forwards; an unregistered name starts
nothing."""

import pytest

from portdeck import claim, cli
from portdeck.registry import load_registry

PORTS = {
    "demo-orders": (18080, 8080),
    "sample-billing": (18081, 8000),
    "demo-catalog": (18082, 8090),
}
THREE_SERVICES_TOML = "\n".join(
    "[[services]]\n"
    f'name = "{name}"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    f'target = "svc/{name}"\n'
    f"remotePort = {remote}\n"
    f"localPort = {local}\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    for name, (local, remote) in PORTS.items()
)


@pytest.fixture
def registered(tmp_path, monkeypatch):
    """Writes the three invented services and replaces the server runner with a recorder."""
    path = tmp_path / "services.toml"
    path.write_text(THREE_SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run_up(argv) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(["up", *argv])
    return caught.value.code


def _live(kubectl, *names) -> None:
    for name in names:
        local, remote = PORTS[name]
        kubectl.respond_live(f"svc/{name}", [f"Forwarding from 127.0.0.1:{local} -> {remote}"])


def _serve_until_live(monkeypatch, kubectl, count) -> None:
    def runner(app, host, port):
        for _ in range(count):
            assert kubectl.idle.acquire(timeout=5)

    monkeypatch.setattr(cli, "_run_server", runner)


def test_up_with_names_starts_only_those_forwards(registered, kubectl, monkeypatch, capsys):
    """Fails if `up` with names starts another forward or reports out of services-file order."""
    _live(kubectl, *PORTS)
    _serve_until_live(monkeypatch, kubectl, 2)
    assert _run_up(["demo-catalog", "demo-orders"]) == 0
    assert sorted(argv[-2] for argv in kubectl.calls) == ["svc/demo-catalog", "svc/demo-orders"]
    assert all(process.returncode is not None for process in kubectl.processes)
    lines = capsys.readouterr().out.splitlines()
    named = [line.split("\t", 1)[0] for line in lines if "\t" in line]
    assert named == ["demo-orders", "demo-catalog"]


def test_up_with_no_names_starts_every_forward(registered, kubectl, monkeypatch):
    """Fails if `up` with no names leaves any registered service's forward unstarted."""
    _live(kubectl, *PORTS)
    _serve_until_live(monkeypatch, kubectl, 3)
    assert _run_up([]) == 0
    assert sorted(argv[-2] for argv in kubectl.calls) == sorted(f"svc/{name}" for name in PORTS)


def test_up_with_an_unregistered_name_starts_nothing(registered, kubectl, capsys):
    """Fails if an unregistered name lets `up` start a forward or a server."""
    assert _run_up(["demo-orders", "not-registered"]) == 2
    err = capsys.readouterr().err
    assert err.endswith("portdeck: not in the services file: not-registered\n")
    assert "Traceback" not in err
    assert kubectl.calls == [] and registered == []


def test_up_names_each_unregistered_name_once_in_order(registered, kubectl, capsys):
    """Fails if the refusal repeats, reorders or omits an unregistered name."""
    assert _run_up(["ghost-a", "demo-orders", "ghost-b", "ghost-a"]) == 2
    err = capsys.readouterr().err
    assert err.endswith("portdeck: not in the services file: ghost-a, ghost-b\n")
    assert kubectl.calls == []


def test_up_refuses_an_unregistered_name_before_taking_the_claim(registered, monkeypatch):
    """Fails if a refused run takes the claim on the services file."""
    taken = []

    def take(path):
        taken.append(path)
        raise AssertionError("the claim was taken")

    monkeypatch.setattr(claim, "take", take)
    assert _run_up(["not-registered"]) == 2
    assert taken == []


def test_up_starts_a_name_given_twice_once(registered, kubectl, monkeypatch):
    """Fails if a repeated name starts its forward more than once."""
    _live(kubectl, "demo-orders")
    _serve_until_live(monkeypatch, kubectl, 1)
    assert _run_up(["demo-orders", "demo-orders"]) == 0
    assert [argv[-2] for argv in kubectl.calls] == ["svc/demo-orders"]


def test_named_keeps_services_file_order_and_every_service_when_empty(tmp_path):
    """Fails if the selection reorders services, copies on no names or matches inexactly."""
    path = tmp_path / "services.toml"
    path.write_text(THREE_SERVICES_TOML)
    services = load_registry(path)
    named = cli._named(services, ["demo-catalog", "demo-orders"])
    assert [s.name for s in named] == ["demo-orders", "demo-catalog"]
    assert cli._named(services, []) is services
    with pytest.raises(cli.UnknownServices, match="^not in the services file: Demo-Orders$"):
        cli._named(services, ["Demo-Orders"])


def test_up_help_names_the_service_argument(capsys):
    """Fails if `portdeck up --help` stops naming the SERVICE argument."""
    with pytest.raises(SystemExit) as caught:
        cli.main(["up", "--help"])
    assert caught.value.code == 0
    assert "SERVICE" in capsys.readouterr().out
