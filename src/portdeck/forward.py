"""`portdeck forward`: one supervised `kubectl port-forward` per registered service.

The one place kubectl is reached; tests replace _start in tests/conftest.py.
The one place ps and kill are run, for leftover forwards; tests replace _run_once there too.
"""

import ipaddress
import json
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent import futures
from contextlib import contextmanager
from dataclasses import dataclass

from portdeck import ports
from portdeck.proxy import (
    LISTING_NAMESPACE_NEEDED,
    LISTING_NO_NAMESPACE,
    LOOPBACK_HOST,
    NAMESPACES_FORBIDDEN,
    READINESS_HEADLESS,
    READINESS_NO_READY_PODS,
    READINESS_READY,
)
from portdeck.registry import Service, dns_label
from portdeck.settings import denied_pattern

MAX_ATTEMPTS = 5
FIRST_WAIT = 1
WAIT_CAP = 30
STATES = ("running", "needs-login", "denied", "failed", "stopped", "not-answering")
KUBECTL = "kubectl"
FORWARDING = "Forwarding from "
HANDLING = "Handling connection for "
LOGIN_EXPIRED = "error: You must be logged in to the server"
PLUGIN_EXIT_PREFIX = "Unable to connect to the server: getting credentials: exec: executable "
PLUGIN_EXIT_MARK = " failed with exit code "
REFUSED_PREFIX = "The connection to the server "
REFUSED_MARK = " was refused"
TAIL_LINES = 20
STOP_GRACE = 5
LIVE_STATES = (
    "starting",
    "running",
    "retrying",
    "needs-login",
    "denied",
    "failed",
    "stopped",
    "not-answering",
)
REASON_LAUNCHING = "launching kubectl port-forward"
REASON_FORWARDING = "kubectl reported forwarding"
REASON_LOGIN_EXPIRED = "kubectl login expired"
REASON_UNREACHABLE = "cluster refused the connection"
REASON_EXITED = "forward exited after running"
REASON_NOT_RUNNING = "forward ended without running"
REASON_DENIED = "context matches the deny-list"
REASON_PORT_TAKEN = "local port already in use"
REASON_STOPPED = "supervisor stopped"
REASON_UNSTARTABLE = "kubectl could not be started"
REASON_SIGNALLED = "kubectl ended by a stop signal"
REASON_ANSWERED = "the address accepted a connection"
REASON_NOT_ANSWERING = "nothing accepted a connection at the address"
NOT_FOUND_DETAIL = f"{KUBECTL}: not found on PATH"
NO_PERMISSION_DETAIL = f"{KUBECTL}: permission denied"
UNSTARTABLE_DETAILS = (NOT_FOUND_DETAIL, NO_PERMISSION_DETAIL)
MISSING_SHAPES = (  # (prefix, end of the resource kind or "" for none, suffix)
    ('error: context "', "", '" does not exist'),
    ("Error from server (NotFound): ", ' "', '" not found'),
)
MISSING_CONTEXT_WORDING = 'failed: context "{name}" does not exist'
MISSING_RESOURCE_WORDING = 'failed: {kind} "{name}" not found'
LIVE_REASONS = (
    REASON_LAUNCHING,
    REASON_FORWARDING,
    REASON_LOGIN_EXPIRED,
    REASON_UNREACHABLE,
    REASON_EXITED,
    REASON_NOT_RUNNING,
    REASON_UNSTARTABLE,
    REASON_DENIED,
    REASON_PORT_TAKEN,
    REASON_STOPPED,
    REASON_SIGNALLED,
    REASON_ANSWERED,
    REASON_NOT_ANSWERING,
)
KIND_REASONS = {
    "needs-login": REASON_LOGIN_EXPIRED,
    "unreachable": REASON_UNREACHABLE,
    "exited": REASON_EXITED,
    "other": REASON_NOT_RUNNING,
    "unstartable": REASON_UNSTARTABLE,
}
ALREADY_RUNNING = "already running"
WAKE_EVERY = 0.5  # longest single wait on the forwards; a signal's handler runs when it returns
SIGNAL_STOP_CODES = (-int(signal.SIGINT), -int(signal.SIGTERM), 0)  # returncodes read as a stop
LIST_TIMEOUT = "10s"
SERVICE_PREFIX = "service/"
FORBIDDEN_PREFIX = "Error from server (Forbidden): "
NO_SERVICES = "No resources found in {namespace} namespace."
NAMESPACE_NOT_FOUND = 'Error from server (NotFound): namespaces "{namespace}" not found'
REASON_NO_CONTEXT = "no context given"
REASON_BAD_NAMESPACE = "namespace is not a valid Kubernetes name"
REASON_LIST_FORBIDDEN = "kubectl was forbidden to list services"
REASON_LIST_FAILED = "kubectl could not list services"
NAMESPACE_PREFIX = "namespace/"
REASON_NAMESPACES_FAILED = "kubectl could not list namespaces"
REASON_CONTEXTS_FAILED = "kubectl could not list contexts"
CONTEXTS_TIMEOUT = 10  # seconds before a context listing that has not ended is killed
REASON_BAD_SERVICE = "service name is not a valid Kubernetes name"
REASON_READINESS_FORBIDDEN = "kubectl was forbidden to read readiness"
REASON_READINESS_FAILED = "kubectl could not read readiness"
SLICE_LABEL = "kubernetes.io/service-name"
SLICE_SELECTOR = "--selector=" + SLICE_LABEL + "={name}"
HEADLESS_IP = "None"
LISTED_START_WAIT = 10
REASON_LISTED_FORBIDDEN = "kubectl was forbidden to read the service"
REASON_LISTED_FAILED = "kubectl could not forward the service"
REASON_LISTED_TIMEOUT = "the forward did not become ready in time"
LISTED_REASONS = (
    REASON_NO_CONTEXT,
    REASON_BAD_NAMESPACE,
    REASON_BAD_SERVICE,
    REASON_LISTED_FORBIDDEN,
    REASON_LOGIN_EXPIRED,
    REASON_UNREACHABLE,
    REASON_LISTED_FAILED,
    REASON_LISTED_TIMEOUT,
)
LEFTOVER_TIMEOUT = 5
LEFTOVER_ENDED = "ended leftover forward {pid}"
LEFTOVER_OTHER = "left recorded process {pid} alone: it no longer runs its recorded kubectl command"
LEFTOVER_NOT_ENDED = "could not end leftover forward {pid}"


@dataclass(frozen=True)
class Outcome:
    name: str
    state: str
    attempts: int
    detail: str


@dataclass(frozen=True)
class LiveState:
    state: str
    reason: str


@dataclass(frozen=True)
class ListedForward:
    port: int
    local_port: int


def kubectl_argv(service: Service) -> list[str]:
    return [
        KUBECTL,
        "--context",
        service.context,
        "--namespace",
        service.namespace,
        "port-forward",
        "--address",
        LOOPBACK_HOST,
        service.target,
        f"{service.local_port}:{service.remote_port}",
    ]


def wait_before(attempt: int) -> int:
    """Seconds to wait after the 1-based attempt that just ended: doubling, capped."""
    return min(FIRST_WAIT * 2 ** (attempt - 1), WAIT_CAP)


def _start(argv: list[str], stderr: int = subprocess.STDOUT) -> subprocess.Popen:
    """The one place kubectl is started; tests replace it."""
    return subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
    )


def _end(process: subprocess.Popen, name: str, report: Callable[[str], None]) -> None:
    """Ends one child: terminate, wait at most STOP_GRACE s, then kill; always reaps it."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=STOP_GRACE)
    except subprocess.TimeoutExpired:
        report(f"{name}: did not end within {STOP_GRACE} s of terminate; killing")
        process.kill()
        process.wait()


class Stop(threading.Event):
    """The supervisor's stop: setting it also ends every tracked port-forward child."""

    def __init__(self, record: Callable[[list[tuple[int, list[str]]]], None] | None = None):
        super().__init__()
        self._lock = threading.Lock()
        self._children: dict[int, tuple[subprocess.Popen, str, Callable[[str], None]]] = {}
        self._live: dict[str, LiveState] = {}
        self._held: set[str] = set()
        self._active: set[str] = set()
        self._wakes: dict[str, threading.Event] = {}
        self._record = record
        self._forwards: dict[int, tuple[int, list[str]]] = {}

    def track(self, process: subprocess.Popen, name: str, report: Callable[[str], None]) -> None:
        with self._lock:
            if not self.is_set() and name not in self._held:
                self._children[id(process)] = (process, name, report)
                if self._record is not None:
                    self._forwards[id(process)] = (process.pid, list(process.args))
                    self._record(list(self._forwards.values()))
                return
        _end(process, name, report)

    def untrack(self, process: subprocess.Popen) -> None:
        with self._lock:
            self._children.pop(id(process), None)
            if self._forwards.pop(id(process), None) is not None:
                self._record(list(self._forwards.values()))

    def mark(self, name: str, state: str, reason: str) -> None:
        with self._lock:
            self._live[name] = LiveState(state, reason)

    def live(self) -> dict[str, LiveState]:
        """A snapshot of every service's live state, safe to read from any thread."""
        with self._lock:
            return dict(self._live)

    def claim(self, name: str) -> bool:
        """Marks the service as supervised and clears its stop-on-request; False if already."""
        with self._lock:
            if name in self._active:
                return False
            self._active.add(name)
            self._held.discard(name)
            self._wakes[name] = threading.Event()
            return True

    def release(self, name: str) -> None:
        with self._lock:
            self._active.discard(name)

    def ended(self, name: str) -> bool:
        """True once the whole supervisor, or this one service, was stopped."""
        with self._lock:
            return self.is_set() or name in self._held

    def pause(self, name: str, seconds: float) -> None:
        """Waits up to seconds; returns at once once the whole supervisor or this service stops."""
        with self._lock:
            if self.is_set() or name in self._held:
                return
            wake = self._wakes.setdefault(name, threading.Event())
        wake.wait(seconds)

    def stop_one(self, name: str) -> None:
        """Stops one service on request: ends its child and holds it from any relaunch."""
        with self._lock:
            self._held.add(name)
            self._live[name] = LiveState("stopped", REASON_STOPPED)
            wake = self._wakes.get(name)
            if wake is not None:
                wake.set()
            keys = [k for k, (_, n, _) in self._children.items() if n == name]
            children = [self._children.pop(k) for k in keys]
        for process, child_name, report in children:
            _end(process, child_name, report)

    def set(self) -> None:
        with self._lock:
            super().set()
            for wake in self._wakes.values():
                wake.set()
            names = list(dict.fromkeys(n for _, n, _ in self._children.values()))
        for name in names:
            self.stop_one(name)


def _attempt(
    argv: list[str],
    name: str,
    port: int,
    report: Callable[[str], None],
    stop: Stop,
    clock: Callable[[], float] | None = None,
) -> tuple[bool, str, float, int | None]:
    """Runs one kubectl to its end, draining every line; returns (ran, bounded output tail,
    seconds it stayed up after kubectl reported forwarding, 0.0 unless `clock` is given,
    kubectl's returncode, None when it could not be started)."""
    try:
        process = _start(argv)
    except FileNotFoundError:
        return False, NOT_FOUND_DETAIL, 0.0, None
    except PermissionError:
        return False, NO_PERMISSION_DETAIL, 0.0, None
    stop.track(process, name, report)
    ran = False
    since = 0.0
    tail: deque[str] = deque(maxlen=TAIL_LINES)
    for line in iter(process.stdout.readline, ""):
        text = line.rstrip("\n")
        if text.startswith(FORWARDING):
            if not ran:
                if clock is not None:
                    since = clock()
                stop.mark(name, "running", REASON_FORWARDING)
                report(f"{name}: running on {LOOPBACK_HOST}:{port}")
                ran = True
        elif not text.startswith(HANDLING) and text.strip():
            tail.append(text.strip())
    returncode = process.wait()
    stop.untrack(process)
    up_for = clock() - since if clock is not None and ran else 0.0
    return ran, " | ".join(tail), up_for, returncode


def _classify(output: str, ran: bool) -> str:
    if not ran and output in UNSTARTABLE_DETAILS:
        return "unstartable"
    lines = output.split(" | ")
    if any(
        line.startswith(LOGIN_EXPIRED)
        or (line.startswith(PLUGIN_EXIT_PREFIX) and PLUGIN_EXIT_MARK in line)
        for line in lines
    ):
        return "needs-login"
    if any(line.startswith(REFUSED_PREFIX) and REFUSED_MARK in line for line in lines):
        return "unreachable"
    if ran:
        return "exited"
    return "other"


def _missing(output: str) -> tuple[str, str, str] | None:
    """The first output line in which kubectl says the context does not exist or a resource of
    any kind is not found, with its parsed resource kind ("" for a context) and name, or None."""
    for line in output.split(" | "):
        for prefix, kind_end, suffix in MISSING_SHAPES:
            if not (
                line.startswith(prefix)
                and line.endswith(suffix)
                and len(line) > len(prefix) + len(suffix)
            ):
                continue
            name = line[len(prefix) : len(line) - len(suffix)]
            kind = ""
            if kind_end:
                kind, found, name = name.partition(kind_end)
                if not found or not kind or kind.split() != [kind]:
                    continue
            if name:
                return line, kind, name
    return None


def _missing_reason(kind: str, name: str) -> str:
    """The live-state reason for a final missing context (kind "") or resource: a fixed wording
    holding only the parsed kind and name, or REASON_NOT_RUNNING when the name holds a quote."""
    if '"' in name:
        return REASON_NOT_RUNNING
    if not kind:
        return MISSING_CONTEXT_WORDING.format(name=name)
    return MISSING_RESOURCE_WORDING.format(kind=kind, name=name)


def _refusal(context: str, namespace: str) -> str | None:
    """The reason a blank context or a malformed namespace is refused before any kubectl call,
    or None when both pass."""
    if not context.strip():
        return REASON_NO_CONTEXT
    if not dns_label(namespace):
        return REASON_BAD_NAMESPACE
    return None


def _read(argv: list[str]) -> tuple[str, int] | None:
    """One kubectl run through _start: its whole output and exit code, or None if it never
    started."""
    try:
        process = _start(argv)
    except OSError:
        return None
    return process.stdout.read(), process.wait()


def _failure(lines: list[str], forbidden: str) -> str | None:
    """The fixed reason for an expired login or a forbidden answer, or None for neither."""
    if _classify(" | ".join(lines), False) == "needs-login":
        return REASON_LOGIN_EXPIRED
    if any(line.startswith(FORBIDDEN_PREFIX) for line in lines):
        return forbidden
    return None


def list_argv(context: str, namespace: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--namespace={namespace}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "services",
        "--output=name",
    ]


def namespace_exists_argv(context: str, namespace: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "namespace",
        namespace,
        "--output=name",
    ]


def _namespace_missing(context: str, namespace: str) -> bool:
    """True only when kubectl's answer holds its exact NotFound line for this one namespace with a
    non-zero exit; any other answer, a forbidden or failed read among them, is False."""
    read = _read(namespace_exists_argv(context, namespace))
    if read is None or read[1] == 0:
        return False
    missing = NAMESPACE_NOT_FOUND.format(namespace=namespace)
    return any(line.strip() == missing for line in read[0].splitlines())


def list_service_names(context: str, namespace: str) -> tuple[str, ...] | str:
    """The service names in one namespace of one context, in kubectl's order, or one fixed
    reason; no kubectl text is ever returned. A blank context or a malformed namespace starts
    no kubectl. An empty listing runs one namespace read; only kubectl's exact NotFound for that
    namespace gives LISTING_NO_NAMESPACE. A blank namespace gives LISTING_NAMESPACE_NEEDED with no
    kubectl; kubectl's exact missing-context line for this context with a non-zero exit gives the
    forward path's _missing_reason for it."""
    refused = _refusal(context, namespace)
    if refused == REASON_BAD_NAMESPACE and not namespace.strip():
        return LISTING_NAMESPACE_NEEDED
    if refused is not None:
        return refused
    read = _read(list_argv(context, namespace))
    if read is None:
        return REASON_LIST_FAILED
    lines = [line.strip() for line in read[0].splitlines() if line.strip()]
    returncode = read[1]
    failure = _failure(lines, REASON_LIST_FORBIDDEN)
    if failure is not None:
        return failure
    missing = _missing(" | ".join(lines)) if returncode != 0 else None
    if missing is not None and missing[1:] == ("", context) and '"' not in context:
        return _missing_reason("", context)
    empty = NO_SERVICES.format(namespace=namespace)
    listed = [line for line in lines if line != empty]
    if returncode != 0 or not all(
        line.startswith(SERVICE_PREFIX) and dns_label(line.removeprefix(SERVICE_PREFIX))
        for line in listed
    ):
        return REASON_LIST_FAILED
    if not listed and _namespace_missing(context, namespace):
        return LISTING_NO_NAMESPACE
    return tuple(line.removeprefix(SERVICE_PREFIX) for line in listed)


def namespaces_argv(context: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "namespaces",
        "--output=name",
    ]


def list_namespace_names(context: str) -> tuple[str, ...] | str:
    """The namespace names of one context, in kubectl's order, or one fixed reason; no kubectl
    text is ever returned. A blank context starts no kubectl. A forbidden answer gives
    NAMESPACES_FORBIDDEN."""
    if not context.strip():
        return REASON_NO_CONTEXT
    read = _read(namespaces_argv(context))
    if read is None:
        return REASON_NAMESPACES_FAILED
    lines = [line.strip() for line in read[0].splitlines() if line.strip()]
    failure = _failure(lines, NAMESPACES_FORBIDDEN)
    if failure is not None:
        return failure
    if read[1] != 0 or not all(
        line.startswith(NAMESPACE_PREFIX) and dns_label(line.removeprefix(NAMESPACE_PREFIX))
        for line in lines
    ):
        return REASON_NAMESPACES_FAILED
    return tuple(line.removeprefix(NAMESPACE_PREFIX) for line in lines)


def contexts_argv() -> list[str]:
    """The one kubectl call that names no context: context names only, no cluster contacted."""
    return [KUBECTL, "config", "get-contexts", "--output=name"]


def list_context_names() -> tuple[str, ...] | str:
    """The kubeconfig's context names, in kubectl's order, or REASON_CONTEXTS_FAILED; no kubectl
    text is ever returned. kubectl's error output is discarded, so no warning reads as a name."""
    try:
        process = _start(contexts_argv(), stderr=subprocess.DEVNULL)
    except OSError:
        return REASON_CONTEXTS_FAILED
    deadline = threading.Timer(CONTEXTS_TIMEOUT, process.kill)
    deadline.start()
    try:
        lines = [line.rstrip("\n") for line in iter(process.stdout.readline, "")]
        returncode = process.wait()
    finally:
        deadline.cancel()
    if returncode != 0:
        return REASON_CONTEXTS_FAILED
    return tuple(line for line in lines if line)


def service_argv(context: str, namespace: str, name: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--namespace={namespace}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "service",
        name,
        "--output=json",
    ]


def slices_argv(context: str, namespace: str, name: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--namespace={namespace}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "endpointslices",
        SLICE_SELECTOR.format(name=name),
        "--output=json",
    ]


def namespace_services_argv(context: str, namespace: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--namespace={namespace}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "service",
        "--output=json",
    ]


def namespace_slices_argv(context: str, namespace: str) -> list[str]:
    return [
        KUBECTL,
        f"--context={context}",
        f"--namespace={namespace}",
        f"--request-timeout={LIST_TIMEOUT}",
        "get",
        "endpointslices",
        "--output=json",
    ]


def _read_json(
    argv: list[str],
    forbidden: str = REASON_READINESS_FORBIDDEN,
    failed: str = REASON_READINESS_FAILED,
) -> dict | str:
    """One kubectl read answering a JSON object, or one fixed reason."""
    read = _read(argv)
    if read is None:
        return failed
    lines = [line.strip() for line in read[0].splitlines() if line.strip()]
    failure = _failure(lines, forbidden)
    if failure is not None:
        return failure
    if read[1] != 0:
        return failed
    try:
        document = json.loads(read[0])
    except ValueError:
        return failed
    if type(document) is not dict:
        return failed
    return document


def _endpoints(slices: dict) -> list[dict] | None:
    """Every endpoint across the slices, or None when any part is not the expected shape."""
    items = slices.get("items")
    if type(items) is not list or any(type(item) is not dict for item in items):
        return None
    endpoints: list[dict] = []
    for item in items:
        listed = item.get("endpoints")
        if listed is None:
            continue
        if type(listed) is not list or any(type(e) is not dict for e in listed):
            return None
        endpoints.extend(listed)
    for endpoint in endpoints:
        conditions = endpoint.get("conditions")
        if conditions is not None and type(conditions) is not dict:
            return None
    return endpoints


def _service_verdict(service: dict) -> str | None:
    """headless or the failed reason when the service object alone decides, else None."""
    spec = service.get("spec")
    if service.get("kind") != "Service" or type(spec) is not dict:
        return REASON_READINESS_FAILED
    if spec.get("clusterIP") == HEADLESS_IP:
        return READINESS_HEADLESS
    return None


def _slices_verdict(slices: dict) -> str:
    """ready, no-ready-pods or the failed reason from one service's endpointslices."""
    endpoints = _endpoints(slices)
    if endpoints is None:
        return REASON_READINESS_FAILED
    # discovery.k8s.io/v1: a ready condition that is absent or null means ready
    if any((e.get("conditions") or {}).get("ready") is not False for e in endpoints):
        return READINESS_READY
    return READINESS_NO_READY_PODS


def service_readiness(context: str, namespace: str, name: str) -> str:
    """One of ready, no-ready-pods or headless for one service, or one fixed reason; no kubectl
    text is ever returned. Headless is decided first, from the service's clusterIP."""
    refused = _refusal(context, namespace)
    if refused is not None:
        return refused
    if not dns_label(name):
        return REASON_BAD_SERVICE
    service = _read_json(service_argv(context, namespace, name))
    if type(service) is str:
        return service
    decided = _service_verdict(service)
    if decided is not None:
        return decided
    slices = _read_json(slices_argv(context, namespace, name))
    if type(slices) is str:
        return slices
    return _slices_verdict(slices)


def _services_by_name(services: dict) -> dict[str, dict] | None:
    """Each service object by its metadata name (first wins), or None when items is not a list of
    objects."""
    items = services.get("items")
    if type(items) is not list or any(type(item) is not dict for item in items):
        return None
    found: dict[str, dict] = {}
    for item in items:
        metadata = item.get("metadata")
        name = metadata.get("name") if type(metadata) is dict else None
        if type(name) is str and name not in found:
            found[name] = item
    return found


def _slice_owner(item: dict) -> object:
    """The slice's SLICE_LABEL value, or None when its metadata or labels are not objects."""
    metadata = item.get("metadata")
    labels = metadata.get("labels") if type(metadata) is dict else None
    return labels.get(SLICE_LABEL) if type(labels) is dict else None


def _owned(slices: dict, name: str) -> dict:
    """What the per-service selector read would answer for name: each slice whose label equals
    name exactly; a non-object item is kept and a non-list items is passed through, so either
    fails alike."""
    items = slices.get("items")
    if type(items) is not list:
        return slices
    return {"items": [i for i in items if type(i) is not dict or _slice_owner(i) == name]}


def namespace_readiness(
    context: str, namespace: str, names: tuple[str, ...]
) -> tuple[str, ...]:
    """service_readiness for every name, in names' order, from at most two namespace-wide reads:
    every service, then every endpointslice, the second only when a service needs it. A failed
    read gives each service that needed it the reason service_readiness gives; no kubectl text
    is returned."""
    refused = _refusal(context, namespace)
    if refused is not None:
        return tuple(refused for _ in names)
    verdicts = {name: REASON_BAD_SERVICE for name in names if not dns_label(name)}
    pending = [name for name in names if name not in verdicts]
    if pending:
        services = _read_json(namespace_services_argv(context, namespace))
        found = _services_by_name(services) if type(services) is dict else None
        for name in pending:
            if type(services) is str:
                verdicts[name] = services
            elif found is None or name not in found:
                verdicts[name] = REASON_READINESS_FAILED
            else:
                decided = _service_verdict(found[name])
                if decided is not None:
                    verdicts[name] = decided
        pending = [name for name in pending if name not in verdicts]
    if pending:
        slices = _read_json(namespace_slices_argv(context, namespace))
        for name in pending:
            verdicts[name] = (
                slices if type(slices) is str else _slices_verdict(_owned(slices, name))
            )
    return tuple(verdicts[name] for name in names)


def _declared_port(context: str, namespace: str, name: str) -> int | str:
    """The first port the service declares, or one fixed reason; no kubectl text is returned."""
    service = _read_json(
        service_argv(context, namespace, name), REASON_LISTED_FORBIDDEN, REASON_LISTED_FAILED
    )
    if type(service) is str:
        return service
    spec = service.get("spec")
    if service.get("kind") != "Service" or type(spec) is not dict:
        return REASON_LISTED_FAILED
    declared = spec.get("ports")
    if type(declared) is not list or not declared or type(declared[0]) is not dict:
        return REASON_LISTED_FAILED
    port = declared[0].get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        return REASON_LISTED_FAILED
    return port


def _listed_argv(context: str, namespace: str, name: str, port: int) -> list[str]:
    return [
        KUBECTL,
        "--context",
        context,
        "--namespace",
        namespace,
        "port-forward",
        "--address",
        LOOPBACK_HOST,
        f"{SERVICE_PREFIX}{name}",
        f":{port}",
    ]


def _listed_port(process: subprocess.Popen) -> int | str:
    """The local port kubectl reports forwarding from, or one fixed reason once it ends without
    one."""
    prefix = f"{FORWARDING}{LOOPBACK_HOST}:"
    tail: deque[str] = deque(maxlen=TAIL_LINES)
    for line in iter(process.stdout.readline, ""):
        text = line.strip()
        if text.startswith(prefix):
            head = text.removeprefix(prefix).partition(" -> ")[0]
            if head.isascii() and head.isdigit() and 1 <= int(head) <= 65535:
                return int(head)
            return REASON_LISTED_FAILED
        elif text:
            tail.append(text)
    kind = _classify(" | ".join(tail), False)
    if kind == "needs-login":
        return REASON_LOGIN_EXPIRED
    if kind == "unreachable":
        return REASON_UNREACHABLE
    return REASON_LISTED_FAILED


@contextmanager
def listed_forward(
    context: str,
    namespace: str,
    name: str,
    *,
    timer: Callable[[float, Callable[[], object]], threading.Timer] = threading.Timer,
) -> Iterator[ListedForward | str]:
    """A short-lived forward to the port the listed service declares, on a local port kubectl
    chooses; yields it or one fixed reason, never kubectl text. A blank context or a malformed
    namespace or name starts no kubectl; kubectl is ended however the block ends."""
    refused = _refusal(context, namespace)
    if refused is None and not dns_label(name):
        refused = REASON_BAD_SERVICE
    port = refused if refused is not None else _declared_port(context, namespace, name)
    if type(port) is str:
        yield port
        return
    try:
        process = _start(_listed_argv(context, namespace, name, port))
    except OSError:
        yield REASON_LISTED_FAILED
        return
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        process.terminate()

    deadline = timer(LISTED_START_WAIT, expire)
    deadline.start()
    try:
        local = _listed_port(process)
        deadline.cancel()
        if local == REASON_LISTED_FAILED and expired.is_set():
            local = REASON_LISTED_TIMEOUT
        yield local if type(local) is str else ListedForward(port, local)
    finally:
        deadline.cancel()
        _end(process, name, lambda line: None)


def supervise(
    service: Service,
    *,
    sleep: Callable[[float], object] | None = None,
    report: Callable[[str], None] | None = None,
    stop: Stop | None = None,
    steady: float | None = None,
    clock: Callable[[], float] | None = None,
) -> Outcome:
    """Runs the service's forward, retrying up to MAX_ATTEMPTS; an expired login stops at once.
    With `steady` set, a run that stayed up at least `steady` s puts the count back to zero."""
    stop = stop or Stop()
    if sleep is None:
        sleep = (
            (lambda seconds: stop.pause(service.name, seconds))
            if isinstance(stop, Stop)
            else stop.wait
        )
    report = report or (lambda line: None)
    argv = kubectl_argv(service)

    def halted() -> bool:
        return stop.ended(service.name) if isinstance(stop, Stop) else stop.is_set()

    timer = (clock or time.monotonic) if steady is not None else None
    output = ""
    attempt = 0
    while True:
        attempt += 1
        if halted():
            if isinstance(stop, Stop):  # a plain Event carries no live state
                stop.mark(service.name, "stopped", REASON_STOPPED)
            return Outcome(service.name, "stopped", attempt - 1, "stopped")
        stop.mark(service.name, "starting", REASON_LAUNCHING)
        ran, output, up_for, returncode = _attempt(
            argv, service.name, service.local_port, report, stop, timer
        )
        kind = _classify(output, ran)
        if kind == "needs-login":
            stop.mark(service.name, "needs-login", REASON_LOGIN_EXPIRED)
            return Outcome(service.name, "needs-login", attempt, output)
        if kind == "unstartable":
            stop.mark(service.name, "failed", KIND_REASONS[kind])
            return Outcome(service.name, "failed", attempt, output)
        missing = None if ran else _missing(output)
        if missing is not None:
            line, missing_kind, missing_name = missing
            stop.mark(service.name, "failed", _missing_reason(missing_kind, missing_name))
            report(f"{service.name}: {line}; not retrying")
            return Outcome(service.name, "failed", attempt, line)
        if returncode in SIGNAL_STOP_CODES and not halted():
            # kubectl handles SIGINT itself: RunPortForwardContext in
            # pkg/cmd/portforward/portforward.go closes its stop channel and exits 0, so 0 is
            # how an interrupt ends kubectl; -SIGINT/-SIGTERM are a signal portdeck did not send.
            stop.mark(service.name, "stopped", REASON_SIGNALLED)
            report(f"{service.name}: {REASON_SIGNALLED}; not retrying")
            return Outcome(service.name, "stopped", attempt, output)
        steady_run = timer is not None and up_for >= steady
        if attempt == MAX_ATTEMPTS and not steady_run:
            break
        if not halted():
            wait = wait_before(attempt)
            stop.mark(service.name, "retrying", KIND_REASONS[kind])
            report(
                f"{service.name}: attempt {attempt} of {MAX_ATTEMPTS} ended ({kind}); "
                f"retrying in {wait} s"
            )
            sleep(wait)
            if steady_run:
                attempt = 0
        elif attempt == MAX_ATTEMPTS:
            break
    if halted():
        stop.mark(service.name, "stopped", REASON_STOPPED)
        return Outcome(service.name, "stopped", MAX_ATTEMPTS, output)
    stop.mark(service.name, "failed", KIND_REASONS[kind])
    return Outcome(service.name, "failed", MAX_ATTEMPTS, output)


def check_address(service: Service, stop: Stop) -> Outcome:
    """One connect check at an address service, sending no bytes: running when anything
    accepts, not-answering otherwise. Starts no kubectl, applies no deny-list, never rechecks."""
    if ports.answers(service.address):
        stop.mark(service.name, "running", REASON_ANSWERED)
        return Outcome(service.name, "running", 1, REASON_ANSWERED)
    stop.mark(service.name, "not-answering", REASON_NOT_ANSWERING)
    return Outcome(service.name, "not-answering", 1, REASON_NOT_ANSWERING)


def start_one(
    service: Service,
    context_deny: tuple[str, ...],
    *,
    sleep: Callable[[float], object] | None = None,
    report: Callable[[str], None] | None = None,
    stop: Stop | None = None,
    steady: float | None = None,
) -> Outcome:
    """Supervises one service unless its context is denied, it is already supervised or its
    local port is taken; a taken port starts no kubectl and makes no retry. An address service
    gets check_address in place of all of these."""
    stop = stop or Stop()
    if service.address is not None:
        return check_address(service, stop)
    pattern = denied_pattern(service.context, context_deny)
    if pattern is not None:
        stop.mark(service.name, "denied", REASON_DENIED)
        return Outcome(
            service.name,
            "denied",
            0,
            f"context {service.context!r} matches PORTDECK_CONTEXT_DENY pattern {pattern!r}",
        )
    if not stop.claim(service.name):
        return Outcome(service.name, "running", 0, ALREADY_RUNNING)
    try:
        if not ports.port_free(service.local_port):
            stop.mark(service.name, "failed", REASON_PORT_TAKEN)
            if report is not None:
                report(
                    f"{service.name}: local port {service.local_port} is already in use; "
                    "not started"
                )
            return Outcome(service.name, "failed", 0, REASON_PORT_TAKEN)
        return supervise(service, sleep=sleep, report=report, stop=stop, steady=steady)
    finally:
        stop.release(service.name)


def forward_all(
    services: Sequence[Service],
    context_deny: tuple[str, ...],
    *,
    sleep: Callable[[float], object] | None = None,
    report: Callable[[str], None] | None = None,
    stop: Stop | None = None,
    steady: float | None = None,
    wait: Callable[[list[futures.Future], float], futures._base.DoneAndNotDoneFutures] | None = None,
) -> tuple[Outcome, ...]:
    """Supervises every allowed service at once; outcomes come back in services-file order.

    Each wait on the forwards lasts at most WAKE_EVERY s, so an interrupt that lands just
    before a wait begins is raised when that wait returns and is never lost; `wait` is
    concurrent.futures.wait unless a test injects one."""
    stop = stop or Stop()
    wait = wait or futures.wait
    if not services:
        return ()
    with futures.ThreadPoolExecutor(max_workers=len(services)) as pool:
        try:
            pending = [
                pool.submit(
                    start_one,
                    s,
                    context_deny,
                    sleep=sleep,
                    report=report,
                    stop=stop,
                    steady=steady,
                )
                for s in services
            ]
            outcomes = []
            for future in pending:
                while not wait([future], WAKE_EVERY).done:
                    continue
                outcomes.append(future.result())
            return tuple(outcomes)
        except BaseException:
            stop.set()
            raise


def ps_argv(pid: int) -> list[str]:
    return ["ps", "-ww", "-o", "args=", "-p", str(pid)]


def kill_argv(pid: int) -> list[str]:
    return ["kill", "-TERM", str(pid)]


def lsof_argv(port: int) -> list[str]:
    return ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fc"]


LISTENING_FAILED = "lsof could not list the listening TCP ports"
LISTENING_ANY = "*"


def listening_argv() -> list[str]:
    return ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fcn"]


def _on_loopback(host: str) -> bool:
    """True for the wildcard `*` or a loopback IP (brackets stripped); resolves no name."""
    if host == LISTENING_ANY:
        return True
    try:
        return ipaddress.ip_address(host.removeprefix("[").removesuffix("]")).is_loopback
    except ValueError:
        return False


def _run_once(argv: list[str]) -> tuple[int, str] | None:
    """The one place ps, kill or lsof runs, to its end: (exit code, stdout), or None if it
    could not start or ran past LEFTOVER_TIMEOUT s; tests replace it."""
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=LEFTOVER_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode, done.stdout


def port_holder(port: int) -> str | None:
    """The command name lsof shows first for a TCP listener on `port`; None when lsof cannot
    start, runs past LEFTOVER_TIMEOUT s, or shows no listener this user may read."""
    looked = _run_once(lsof_argv(port))
    if looked is None:
        return None
    for line in looked[1].splitlines():
        if line.startswith("c") and line[1:].strip():
            return line[1:].strip()
    return None


def local_listeners(
    own_port: int, services: Sequence[Service]
) -> tuple[tuple[int, str], ...] | str:
    """Runs listening_argv() once through _run_once and keeps no process id."""
    looked = _run_once(listening_argv())
    if looked is None or looked[0] != 0:
        return LISTENING_FAILED
    excluded = {own_port} | {
        s.local_port for s in services if s.address is None and s.local_port is not None
    }
    command = None
    found = set()
    for line in looked[1].splitlines():
        if line.startswith("p"):
            command = None
        elif line.startswith("c"):
            command = line[1:].strip() or None
        elif line.startswith("n"):
            host, _, number = line[1:].rpartition(":")
            if (
                command is not None
                and number.isascii()
                and number.isdigit()
                and 1 <= int(number) <= 65535
                and _on_loopback(host)
                and int(number) not in excluded
            ):
                found.add((int(number), command))
    return tuple(sorted(found))


def end_leftovers(
    recorded: Sequence[tuple[int, Sequence[str]]], report: Callable[[str], None]
) -> None:
    """For each recorded forward, in order: if ps shows its pid running exactly its recorded
    command, joined by single spaces, send it SIGTERM; if the pid runs anything else, name it and
    leave it alone; if it is gone, or ps fails or prints nothing, skip it. Signals no other pid."""
    for pid, argv in recorded:
        looked = _run_once(ps_argv(pid))
        if looked is None or looked[0] != 0 or not looked[1].strip():
            continue
        if looked[1].strip() != " ".join(argv):
            report(LEFTOVER_OTHER.format(pid=pid))
            continue
        ended = _run_once(kill_argv(pid))
        if ended is not None and ended[0] == 0:
            report(LEFTOVER_ENDED.format(pid=pid))
        else:
            report(LEFTOVER_NOT_ENDED.format(pid=pid))
