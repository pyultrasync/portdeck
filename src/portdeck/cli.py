"""The `portdeck` command line: its parser, its help text and one function per command."""

import argparse
import dataclasses
import os
import signal
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

if sys.platform not in ("darwin", "linux"):  # ahead of the imports below: Windows has no fcntl
    print("portdeck: unsupported system; portdeck runs on macOS and Linux", file=sys.stderr)
    raise SystemExit(2)

import uvicorn

from portdeck import __version__, claim, ports, services_rewrite, settings_rewrite
from portdeck.forward import (
    Stop,
    check_address,
    end_leftovers,
    forward_all,
    list_context_names,
    list_namespace_names,
    list_service_names,
    listed_forward,
    local_listeners,
    namespace_readiness,
    port_holder,
    start_one,
)
from portdeck.proxy import LOOPBACK_HOST, build_app
from portdeck.registry import RegistryError, Service, load_registry
from portdeck.settings import (
    DEFAULT_PORT,
    DEFAULT_REGISTRY,
    USER_FILE,
    Settings,
    SettingsError,
    current_discovery_contexts,
    denied_pattern,
    resolve_settings,
)

DESCRIPTION = (
    "A local dashboard for backend APIs: Kubernetes services it port-forwards to, and URL "
    "services at an address on this machine or a remote host. Register services, browse their "
    "OpenAPI endpoints and send requests composed in a form. It binds 127.0.0.1 only."
)
REGISTRY_READ = f"the services file at PORTDECK_REGISTRY (default {DEFAULT_REGISTRY})"
KUBECTL_READ = (
    "runs kubectl port-forward with each service's --context, which reads your kubeconfig"
)
SPEC_READ = "when the page asks, each service's OpenAPI document from its forwarded local port"
COMMAND_READS = {
    "settings": (
        f"Reads: the settings file {USER_FILE}, under the PORTDECK_* "
        "environment variables."
    ),
    "services": f"Reads: the settings, then {REGISTRY_READ}.",
    "serve": f"Reads: the settings and {REGISTRY_READ}; {SPEC_READ}.",
    "forward": f"Reads: the settings and {REGISTRY_READ}; {KUBECTL_READ}.",
    "up": (
        f"Reads: the settings and {REGISTRY_READ}, created empty if missing; "
        f"{KUBECTL_READ}; {SPEC_READ}."
    ),
    "edit": (
        f"Reads: the settings, then {REGISTRY_READ}; with --confirm, saves an owner-only copy "
        "beside it and rewrites it."
    ),
    "remove": (
        f"Reads: the settings, then {REGISTRY_READ}; with --confirm, saves an owner-only copy "
        "beside it and rewrites it."
    ),
    "set": (
        f"Reads: the settings file {USER_FILE}; with --confirm, saves an owner-only copy beside "
        "it and rewrites it, or creates it owner-only if missing."
    ),
}
DASHBOARD_PORT = f"serves the dashboard on 127.0.0.1 at PORTDECK_PORT (default {DEFAULT_PORT})"
FORWARD_PORTS = "listens on 127.0.0.1 at each service's localPort from the services file"
COMMAND_PORTS = {
    "serve": f"Ports: {DASHBOARD_PORT}.",
    "forward": f"Ports: {FORWARD_PORTS}.",
    "up": (
        f"Ports: {DASHBOARD_PORT}; each started forward listens on 127.0.0.1 at its service's "
        "localPort from the services file."
    ),
}
UP_DEFAULT = "by default no forward is started at launch, and each one is started from the page"
COMMAND_STOP = "Runs until stopped: press Ctrl-C or send a plain kill (SIGTERM)."


def _command_help(name: str) -> str:
    """One command's --help description: what it reads, then its ports and how to stop it when it
    keeps running."""
    parts = [COMMAND_READS[name]]
    if name in COMMAND_PORTS:
        parts += [COMMAND_PORTS[name], COMMAND_STOP]
    return " ".join(parts)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="portdeck", description=DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"portdeck {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser(
        "settings", help="print the resolved settings and exit",
        description=_command_help("settings"),
    )
    sub.add_parser(
        "services", help="list the registered services and exit",
        description=_command_help("services"),
    )
    sub.add_parser(
        "serve", help="serve the dashboard on 127.0.0.1 at the configured port",
        description=_command_help("serve"),
    )
    sub.add_parser(
        "forward", help="start and supervise one kubectl port-forward per registered service",
        description=_command_help("forward"),
    )
    up_parser = sub.add_parser(
        "up", help=f"serve the dashboard; {UP_DEFAULT}",
        description=f"Serve the dashboard; {UP_DEFAULT}. {_command_help('up')}",
    )
    up_parser.add_argument(
        "names",
        nargs="*",
        metavar="SERVICE",
        help="start these registered services' forwards at launch (default: none)",
    )
    edit_parser = sub.add_parser(
        "edit", help="change keys of one registered service in the services file",
        description=_command_help("edit"),
    )
    edit_parser.add_argument("name", metavar="SERVICE", help="the registered service to change")
    edit_parser.add_argument(
        "changes", nargs="+", metavar="KEY=VALUE",
        help="a key the entry already sets and its new value",
    )
    edit_parser.add_argument(
        "--confirm", action="store_true", help="write the previewed change (default: preview only)"
    )
    remove_parser = sub.add_parser(
        "remove", help="remove one registered service from the services file",
        description=_command_help("remove"),
    )
    remove_parser.add_argument("name", metavar="SERVICE", help="the registered service to remove")
    remove_parser.add_argument(
        "--confirm", action="store_true", help="write the previewed removal (default: preview only)"
    )
    set_parser = sub.add_parser(
        "set", help="change one setting in the per-user settings file",
        description=_command_help("set"),
    )
    set_parser.add_argument(
        "change", metavar="KEY=VALUE", help="a PORTDECK_* setting and its new value"
    )
    set_parser.add_argument(
        "--confirm", action="store_true", help="write the previewed change (default: preview only)"
    )
    return parser


def _shown(value: object) -> str:
    """One resolved setting as one line: a switch is on or off, a list is joined, nothing is
    (none)."""
    if type(value) is bool:
        return "on" if value else "off"
    if type(value) is tuple:
        return ", ".join(value) or "(none)"
    if value is None:
        return "(none)"
    return str(value)


def _report(line: str) -> None:
    """Prints one status line to stderr at once, ahead of anything the command prints next."""
    print(f"portdeck: {line}", file=sys.stderr, flush=True)


@contextmanager
def _terminate_as_interrupt():
    """On the main thread, SIGTERM raises KeyboardInterrupt the way Ctrl-C does; on exit the
    SIGTERM handler installed before is put back, on every path."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)


def _settings_command() -> int:
    try:
        settings = resolve_settings(os.environ, report=_report, report_missing=True)
    except SettingsError as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    for field in dataclasses.fields(settings):
        print(f"{field.name.replace('_', ' ')}: {_shown(getattr(settings, field.name))}")
    return 0


NO_CONTEXT_REFUSED = "no cluster context is refused; PORTDECK_CONTEXT_DENY is empty"


def _load_services(settings: Settings) -> tuple[Service, ...]:
    """The registered services; with an empty deny list and a Kubernetes service among them, one
    line says no cluster context is refused."""
    services = load_registry(settings.registry_path)
    if not settings.context_deny and any(s.address is None for s in services):
        _report(NO_CONTEXT_REFUSED)
    return services


SERVICES_FILE_LINE = "services file {path}"
SERVICES_HEADER = "name\tenvironment\tcontext\tnamespace\ttarget\tports\taccess\tdeny"
DENIED_MARK = "denied"
ALLOWED_MARK = "allowed"


def _services_command() -> int:
    try:
        settings = resolve_settings(os.environ, report=_report)
        _report(SERVICES_FILE_LINE.format(path=settings.registry_path))
        services = _load_services(settings)
    except (SettingsError, RegistryError) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    print(SERVICES_HEADER)
    for s in services:
        access = "read-only" if s.read_only else "read-write"
        if s.address is not None:
            fields = (s.name, s.environment, "", "", s.address, "", access, "")
        else:
            ports = f"{s.local_port}->{s.remote_port}"
            denied = denied_pattern(s.context, settings.context_deny) is not None
            deny = DENIED_MARK if denied else ALLOWED_MARK
            fields = (s.name, s.environment, s.context, s.namespace, s.target, ports, access, deny)
        print("\t".join(fields))
    return 0


ADDRESS_NOT_YET = "service {name}: an address entry cannot be used by {command} yet"


PAGE_PORT_HELD = "dashboard port {port} on {host} is already in use"
PAGE_PORT_HOLDER = "{line} by {holder}"


class PagePortHeld(RuntimeError):
    """The dashboard port is held; str(error) is the one line to show."""


def _check_page_port(port: int) -> None:
    """Raises PagePortHeld when ports.held_on finds `port` held, naming the holder if lsof reads
    it."""
    host = ports.held_on(port)
    if host is None:
        return
    line = PAGE_PORT_HELD.format(port=port, host=host)
    holder = port_holder(port)
    if holder is not None:
        line = PAGE_PORT_HOLDER.format(line=line, holder=holder)
    raise PagePortHeld(line)


def _run_server(app, host: str, port: int) -> None:
    """The one place a listener is started; tests replace it. uvicorn's own access log is off:
    portdeck writes each request line itself. Its own date and server headers are off, so a relayed
    answer carries only the service's."""
    uvicorn.run(
        app, host=host, port=port, access_log=False, date_header=False, server_header=False
    )


def _serve_command() -> int:
    try:
        settings = resolve_settings(os.environ, report=_report)
        _check_page_port(settings.port)
        services = _load_services(settings)
    except (SettingsError, RegistryError, PagePortHeld) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    checked = Stop()
    app = build_app(
        services,
        settings,
        request_log=_report,
        address_check=lambda service: check_address(service, checked),
        address_states=checked.live,
    )
    _run_server(app, host=LOOPBACK_HOST, port=settings.port)
    return 0


def _forward_command() -> int:
    try:
        settings = resolve_settings(os.environ, report=_report)
        services = _load_services(settings)
        held = claim.take(settings.registry_path)
        claim.mark(settings.registry_path, None)
    except (SettingsError, RegistryError, claim.ClaimError) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    try:
        with _terminate_as_interrupt():
            outcomes = forward_all(
                services,
                settings.context_deny,
                report=lambda line: print(f"portdeck: {line}", file=sys.stderr),
                stop=Stop(record=lambda forwards: claim.record(held, forwards)),
                steady=settings.forward_steady,
            )
    except KeyboardInterrupt:
        print("portdeck: forward stopped", file=sys.stderr)
        return 130
    finally:
        claim.unmark(settings.registry_path)
        claim.remove(settings.registry_path, held)
        claim.release(held)
    for o in outcomes:
        print(f"{o.name}\t{o.state}\t{o.attempts}\t{o.detail}")
    if all(s.address is not None for s in services):
        return 0 if all(o.state == "running" for o in outcomes) else 1
    return 1 if outcomes else 0


def _changes(pairs: list[str]) -> dict[str, object]:
    """KEY=VALUE arguments as one change: a port or seconds key's digits become a whole number and
    readOnly's true or false a flag; every other value stays text for the loader's own checks."""
    values: dict[str, object] = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            raise services_rewrite.RewriteRefused(f"{pair!r} is not KEY=VALUE; nothing was changed")
        if key in values:
            raise services_rewrite.RewriteRefused(
                f"{key} is given more than once; nothing was changed"
            )
        kind = services_rewrite.KINDS.get(key)
        if kind in ("port", "seconds") and raw.isascii() and raw.isdecimal():
            values[key] = int(raw)
        elif kind == "flag" and raw in ("true", "false"):
            values[key] = raw == "true"
        else:
            values[key] = raw
    return values


def _rewrite_command(name: str, pairs: list[str] | None, confirm: bool) -> int:
    """Prints the preview of changing (pairs given) or removing (pairs None) one services entry;
    writes it through the guarded apply only with --confirm."""
    try:
        settings = resolve_settings(os.environ, report=_report)
        path = settings.registry_path
        _report(SERVICES_FILE_LINE.format(path=path))
        if pairs is None:
            request = services_rewrite.Cut(name)
        else:
            request = services_rewrite.Change(name, _changes(pairs))
        _load_services(settings)
        shown: services_rewrite.Rewrite = services_rewrite.preview(
            services_rewrite.read_services(path), path, request, confirmed=True
        )
        print(shown.text, end="" if shown.text.endswith("\n") else "\n", flush=True)
        if not confirm:
            _report("nothing written; run again with --confirm to write it")
            return 0
        copy = services_rewrite.apply(path, request, shown.proof, confirmed=True)
    except (SettingsError, RegistryError, services_rewrite.RewriteRefused) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    _report(f"services file {path} rewritten; the earlier file is saved as {copy}")
    return 0


SETTINGS_FILE_LINE = "settings file {path}"
SET_OVERRIDDEN = settings_rewrite.SET_OVERRIDDEN


def _set_command(pair: str, confirm: bool) -> int:
    """Prints the changed line of one setting in the per-user settings file; writes it only with
    --confirm."""
    try:
        change = settings_rewrite.plan(pair)
        _report(SETTINGS_FILE_LINE.format(path=change.path))
        old = f"({change.key} not set)" if change.old_line is None else change.old_line
        print(f"- {old}\n+ {change.new_line}", flush=True)
        if os.environ.get(change.key, "").strip():
            _report(SET_OVERRIDDEN.format(key=change.key))
        if change.after == change.before:
            _report("nothing written; the file already holds this line")
            return 0
        if not confirm:
            _report("nothing written; run again with --confirm to write it")
            return 0
        copy = settings_rewrite.write(change)
    except (SettingsError, services_rewrite.RewriteRefused) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    if copy is None:
        _report(f"settings file {change.path} created")
    else:
        _report(f"settings file {change.path} rewritten; the earlier file is saved as {copy}")
    return 0


UNKNOWN_SERVICES = "not in the services file: {names}"


class UnknownServices(RuntimeError):
    """A name given to up is not registered; str(error) is the one line to show."""


def _named(services: tuple[Service, ...], names: list[str]) -> tuple[Service, ...]:
    """The services `names` selects, in services-file order, each once; every service when
    `names` is empty. Raises UnknownServices naming each unregistered name once, in the order
    given."""
    if not names:
        return services
    registered = {s.name for s in services}
    unknown = [n for n in dict.fromkeys(names) if n not in registered]
    if unknown:
        raise UnknownServices(UNKNOWN_SERVICES.format(names=", ".join(unknown)))
    chosen = set(names)
    return tuple(s for s in services if s.name in chosen)


EMPTY_SERVICES = "# portdeck services file: append one [[services]] table per service.\n"

DEFER_NEEDS_PAGE_FORWARD = (
    "PORTDECK_UP_DEFER_FORWARD is on but PORTDECK_PAGE_FORWARD is off; "
    "up could start no forward"
)


def _create_services_file(path: Path) -> bool:
    """Creates an owner-only services file holding no services; False if `path` already exists."""
    try:
        missing = [d for d in (path.parent, *path.parent.parents) if not d.exists()]
        for directory in reversed(missing):
            directory.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    except OSError as error:
        raise RegistryError(f"cannot create services file {path}: {error.strerror}") from None
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(EMPTY_SERVICES)
    return True


def _up_command(names: list[str] | None = None) -> int:
    """Serves on the main thread until interrupted, with the supervisor on one worker. The worker
    prints each forward's final state once, when they have all ended; the interrupt stops the
    server, ends every forward, waits for the worker and prints the stop line. A missing services
    file is first created empty and owner-only. With PORTDECK_PAGE_FORWARD on, the page routes
    start or stop one forward on the same stop. With PORTDECK_PAGE_ADD_SERVICE on, the page routes
    preview and append one read-only service entry. A dashboard port held on 127.0.0.1 or
    0.0.0.0 is refused with exit 2, in one line naming the holder when lsof reads it, before the
    services file is created or the claim taken. A services file claimed by another up or forward
    run is refused with exit 2 before any forward starts. The page route lists one namespace's
    service names in a context PORTDECK_DISCOVERY_CONTEXTS names, a list read again from the
    settings file on each discovery request. With PORTDECK_PAGE_DISCOVERY on, the page
    route probes one service's forward for its document. With PORTDECK_UP_DEFER_FORWARD on, which
    a blank value is when PORTDECK_PAGE_FORWARD is on, no forward starts at launch except those of
    services named on the command line; each other starts from the page, and with it set on and
    PORTDECK_PAGE_FORWARD off, up refuses with exit 2 before anything else. With
    PORTDECK_DISCOVERY_CONTEXTS set and PORTDECK_PAGE_DISCOVERY on, the page route probes one
    listed service over a short-lived forward. Names given on the command line select the
    services whose forwards start at launch, in services-file order and each once; an
    unregistered name is refused with exit 2, in one line naming each one, before the claim is
    taken or any forward starts. A service removed by hand from the services file while up runs
    leaves the page and its routes; its forward ends. At launch every address entry in the
    services file is checked once through start_one, whatever PORTDECK_UP_DEFER_FORWARD and the
    names say; no kubectl runs for one. A spec or relay request for an address entry first checks
    that entry alone, through check_address on the same stop, and is refused while it is not
    answering."""
    try:
        settings = resolve_settings(os.environ, report=_report)
        if settings.up_defer_forward and not settings.page_forward:
            raise SettingsError(DEFER_NEEDS_PAGE_FORWARD)
        _check_page_port(settings.port)
        if _create_services_file(settings.registry_path):
            print(f"portdeck: created empty services file {settings.registry_path}", flush=True)
        services = _load_services(settings)
        started = _named(services, names or [])
        held = claim.take(settings.registry_path)
        claim.mark(settings.registry_path, settings.port)
    except (SettingsError, RegistryError, claim.ClaimError, PagePortHeld, UnknownServices) as error:
        print(f"portdeck: {error}", file=sys.stderr)
        return 2
    if settings.up_end_leftovers:
        end_leftovers(claim.recorded(held), _report)
    stop = Stop(record=lambda forwards: claim.record(held, forwards))

    def forward() -> None:
        deferred = settings.up_defer_forward and not names
        chosen = {s.name for s in started}
        launched = tuple(
            s for s in services if s.address is not None or (not deferred and s.name in chosen)
        )
        if not launched:
            return
        outcomes = forward_all(
            launched,
            settings.context_deny,
            report=lambda line: print(f"portdeck: {line}", file=sys.stderr),
            stop=stop,
            steady=settings.forward_steady,
        )
        for o in outcomes:
            print(f"{o.name}\t{o.state}\t{o.attempts}\t{o.detail}", flush=True)

    worker = threading.Thread(target=forward, name="portdeck-up-forward")
    page_threads: list[threading.Thread] = []

    def start_page_forward(service: Service) -> None:
        thread = threading.Thread(
            target=start_one,
            args=(service, settings.context_deny),
            kwargs={
                "report": lambda line: print(f"portdeck: {line}", file=sys.stderr),
                "stop": stop,
                "steady": settings.forward_steady,
            },
            name="portdeck-up-page-forward",
        )
        page_threads.append(thread)
        thread.start()

    app = build_app(
        services,
        settings,
        live=stop.live,
        page_forward=(start_page_forward, lambda service: stop.stop_one(service.name)),
        services_file=settings.registry_path,
        list_services=list_service_names,
        read_readiness=namespace_readiness,
        spec_probe=True,
        listed_forward=listed_forward,
        request_log=_report,
        drop_removed=lambda service: stop.stop_one(service.name),
        end_forward=lambda service: stop.stop_one(service.name),
        list_namespaces=list_namespace_names,
        list_contexts=list_context_names,
        listening=local_listeners,
        address_check=lambda service: check_address(service, stop),
        read_allow_list=lambda in_force: current_discovery_contexts(os.environ, in_force),
    )
    print(f"portdeck: dashboard at http://{LOOPBACK_HOST}:{settings.port}/", flush=True)
    try:
        with _terminate_as_interrupt():
            worker.start()
            _run_server(app, host=LOOPBACK_HOST, port=settings.port)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join()
        for thread in page_threads:
            thread.join()
        claim.unmark(settings.registry_path)
        claim.remove(settings.registry_path, held)
        claim.release(held)
    print("portdeck: up stopped", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_usage(sys.stderr)
        raise SystemExit(2)
    commands = {
        "settings": _settings_command,
        "services": _services_command,
        "serve": _serve_command,
        "forward": _forward_command,
        "up": lambda: _up_command(args.names),
        "edit": lambda: _rewrite_command(args.name, args.changes, args.confirm),
        "remove": lambda: _rewrite_command(args.name, None, args.confirm),
        "set": lambda: _set_command(args.change, args.confirm),
    }
    raise SystemExit(commands[args.command]())


if __name__ == "__main__":
    main()
