"""The same-origin proxy app: the dashboard page, the relay and the spec route to forwarded services.

build_app only builds the app; it opens no socket. Every relayed call and spec fetch passes the
six checks in docs/DESIGN.md under "The local proxy is a security surface".
"""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import ssl
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from starlette.routing import Route

from portdeck import services_rewrite, settings_rewrite, writer
from portdeck.call_history import CallHistory
from portdeck.document import DocumentError, DocumentTooLarge, read_document
from portdeck.page import (  # noqa: F401
    ACCESS_LABEL,
    ACCESS_READ_ONLY,
    ACCESS_READ_WRITE,
    ADD_BOX_STYLE,
    ADD_CONFIRM_PATH,
    ADD_DONE,
    ADD_DONE_MANY,
    ADD_ENABLE_NOTE,
    ADD_FOLD,
    ADD_MISSING_MANY,
    ADD_MISSING_ONE,
    ADD_NOTE_ID,
    ADD_OPEN,
    ADD_PREVIEW_PATH,
    ADD_SCRIPT,
    ADD_SECTION,
    ADD_SECTION_OPEN,
    ADD_SUMMARY,
    ADDRESS_ADD_ID,
    ADDRESS_ADD_SCRIPT,
    ADDRESS_ADD_SECTION,
    ADDRESS_ANSWERING,
    ADDRESS_CHECK_PATH,
    ADDRESS_FIELD_LABELS,
    ADDRESS_FIELDS,
    ADDRESS_INVALID,
    ADDRESS_KEYS_AT,
    ADDRESS_KEYS_SOURCE,
    ADDRESS_LIST_ADD_LABEL,
    ADDRESS_LIST_CHECK_LABEL,
    ADDRESS_LIST_EMPTY,
    ADDRESS_LIST_ID,
    ADDRESS_LIST_LINES_LABEL,
    ADDRESS_LIST_PHRASES,
    ADDRESS_LIST_PORTS_LABEL,
    ADDRESS_LIST_PORTS_NONE,
    ADDRESS_LIST_REGISTERED,
    ADDRESS_LIST_SCRIPT,
    ADDRESS_LIST_SECTION,
    ADDRESS_LIST_SKIPPED,
    ADDRESS_LIST_UNCHECKED,
    ADDRESS_NOT_ANSWERING,
    ADDRESS_UNTRUSTED,
    ANSWER_LIVE_MARKUP,
    ANSWER_SELECTOR,
    BANNER_CLASS,
    BASE_PATH_HEADER,
    BATCH_HEAD_LABELS,
    BATCH_OPEN_LABEL,
    BATCH_PRESS_ID,
    BATCH_SECTION,
    BATCH_SELECT_ALL,
    BATCH_SELECT_ALL_ID,
    BATCH_SUMMARY_ID,
    CARD_TABLE_STYLE,
    CATALOG_BLANK,
    CATALOG_COLUMNS,
    CATALOG_EMPTY_ELEMENT,
    CATALOG_EMPTY_ID,
    CATALOG_EVERY_MS,
    CATALOG_HEAD,
    CATALOG_HEADING,
    CATALOG_LABELS,
    CATALOG_LOAD_AGAIN,
    CATALOG_LOADED,
    CATALOG_LOADING,
    CATALOG_NO_MATCH_CLOSE,
    CATALOG_NO_MATCH_OPEN,
    CATALOG_NOT_LOADED,
    CATALOG_OPEN,
    CATALOG_RUNNING,
    CATALOG_VIEW,
    CONTEXT_ADD_LABEL,
    CONTEXT_ADDED,
    CONTEXT_ALLOWED,
    CONTEXT_APPLY_PATH,
    CONTEXT_CONFIRM_LABEL,
    CONTEXT_MARKS,
    CONTEXT_NEITHER,
    CONTEXT_PREVIEW_PATH,
    CONTEXT_REFUSED,
    CONTEXT_UNCHANGED,
    CONTEXTS_HEADING,
    CONTEXTS_ID,
    CONTEXTS_NONE,
    CONTEXTS_PATH,
    CONTEXTS_SCRIPT,
    CONTEXTS_SECTION,
    CONTROL_ENDED,
    CONTROL_FOLLOW,
    CONTROL_FOLLOW_AT,
    CONTROL_HEAD,
    CONTROL_NEXT,
    CONTROL_RUNNING,
    CONTROL_SCRIPT,
    CONTROL_SETTLED,
    CONTROL_STYLE,
    DISABLED_STYLE,
    DISCOVERY_EMPTY,
    DISCOVERY_EMPTY_ID,
    DISCOVERY_EMPTY_LINE,
    DISCOVERY_HEAD,
    DISCOVERY_INTRO,
    DISCOVERY_INTRO_ID,
    DISCOVERY_PANEL_OPEN,
    DISCOVERY_PATH,
    DISCOVERY_SETTINGS,
    DROP_DOCUMENT,
    DROP_DOCUMENT_AT,
    DROP_LEFT,
    DROP_LEFT_AT,
    DROP_LOAD,
    DROP_LOAD_AT,
    DROP_SHOW,
    DROP_SHOW_AT,
    EDIT_APPLY_PATH,
    EDIT_DONE,
    EDIT_FIELD_LABELS,
    EDIT_FIELDS,
    EDIT_HEADING,
    EDIT_ID,
    EDIT_LABEL,
    EDIT_PREVIEW_PATH,
    EDIT_SAVED_AS,
    EDIT_SCRIPT,
    EDIT_UNCHANGED,
    EMPTY_CARD_BUTTON,
    EMPTY_CARD_BUTTON_ID,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_FIND_ELEMENT,
    EMPTY_CARD_ID,
    EMPTY_CARD_LINE,
    EMPTY_CARD_TITLE,
    EMPTY_MESSAGE,
    FIELD_LABELS,
    FILTER_ELEMENT,
    FILTER_LABEL,
    FILTER_SCRIPT,
    FONT_STACK,
    FOOTER_ADDRESS_AT,
    FOOTER_ELEMENT,
    FOOTER_SERVE,
    FOOTER_UP,
    FORWARD_DOT_STYLE,
    FORWARD_HOOK_OFF,
    FORWARD_HOOK_ON,
    FORWARD_MARK_OFF,
    FORWARD_MARK_ON,
    FORWARD_PHRASES,
    FREE_BAD_BODY,
    FREE_BAD_HEADER,
    FREE_BAD_PATH,
    FREE_BAD_QUERY,
    FREE_LABEL,
    FREE_NO_NAME,
    FREE_SCRIPT,
    FREE_SECTION,
    GATE_LOAD,
    GATE_LOAD_AT,
    GATE_POLL_AT,
    GATE_START,
    GATE_START_AT,
    GATE_UNREAD,
    HISTORY_ANSWERED,
    HISTORY_INEXACT,
    HISTORY_LABEL,
    HISTORY_NONE,
    HISTORY_REDIRECT,
    HISTORY_SCRIPT,
    HISTORY_SECTION,
    HISTORY_SEND,
    HISTORY_UNANSWERED,
    JOIN_SKIPPED,
    LISTENING_PATH,
    LISTING_COUNT,
    LISTING_COUNT_ID,
    LISTING_OPEN,
    LISTING_REGISTERED,
    LISTING_SCRIPT,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    LOAD_GAVE_UP,
    LOAD_UNREACHABLE,
    LOOPBACK_HOST,
    NAMESPACES_LIST_ID,
    NAMESPACES_PATH,
    NAMESPACES_SCRIPT,
    NARROW_OPEN,
    NO_DOCUMENT_MARK,
    NOTICE_STYLE,
    ONE_PRESS_ADDABLE,
    ONE_PRESS_NOT_ADDED,
    ONE_PRESS_PATH,
    ONE_PRESS_PROBE_SETTING,
    OPERATION_METHODS,
    PAGE,
    PAGE_FONT,
    PAGE_ICON,
    PAGE_SPACING,
    PAGE_STYLE,
    PAGE_TEXT,
    PAGE_VIEWPORT,
    PANEL_LINES_STYLE,
    PORT_TAKEN_ELEMENT,
    PORT_TAKEN_HINT,
    PORT_TAKEN_LINE,
    PORT_TAKEN_MIN,
    PORT_TAKEN_REASON,
    PRESS_ADD_LABEL,
    PRESS_ADDED_AS,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    PRESS_CHECK_LABEL,
    PRESS_NEEDS,
    PRESS_NOT_ADDED,
    PRESS_OUTCOMES,
    PRESS_PROBING_OFF_LINE,
    PRESS_RENAMED,
    PRESS_RENAMED_TO,
    PRESS_SCRIPT,
    PRESS_TONES,
    PROBE_FORWARD_FAILED,
    PROBE_FOUND,
    PROBE_NO_DOCUMENT,
    PROBE_NOT_HTTP,
    PROBE_PHRASES,
    PROBE_REFUSED,
    PROBE_STATES,
    PROBE_TIMED_OUT,
    PROBE_WEB_PAGE,
    PROXY_METHODS,
    RAIL_BODY_ID,
    RAIL_CLOSED,
    RAIL_HEADING,
    RAIL_HIDE,
    RAIL_NARROW,
    RAIL_SCRIPT,
    RAIL_SHOW,
    RAIL_STYLE,
    RAIL_TOGGLE_ID,
    RAIL_WIDE,
    READ_ONLY_MARK,
    READ_ONLY_METHODS,
    REASON_NOT_STARTED,
    REFUSED_HEADER,
    REFUSED_ROW,
    REFUSED_ROW_AT,
    REFUSED_ROW_LINE,
    REFUSED_ROW_START,
    REMOVE_APPLY_PATH,
    REMOVE_CANCEL_LABEL,
    REMOVE_CONFIRM_LABEL,
    REMOVE_DONE,
    REMOVE_LABEL,
    REMOVE_NOTICE_ELEMENT,
    REMOVE_NOTICE_ID,
    REMOVE_PREVIEW_PATH,
    REMOVE_SAVED_AS,
    REMOVE_SCRIPT,
    REQUIRED_MARK,
    REQUIRED_MARKUP,
    RESULT_TONES,
    SCALAR_INTEGRITY,
    SERVICES_HEAD_ID,
    SERVICES_HEAD_OPEN,
    SERVICES_HEAD_STYLE,
    SERVICES_PANEL_OPEN,
    SERVICES_READ_HEADER,
    SETTINGS_KIND_ADDRESS,
    SETTINGS_KIND_KUBERNETES,
    SETTINGS_ROUTE,
    SHELL_CLOSED,
    SHELL_OPEN,
    SOURCE_ADDRESS,
    SOURCE_CHOICE_ID,
    SOURCE_DEFAULT_AT,
    SOURCE_KUBERNETES,
    SOURCE_LABEL,
    SOURCE_LABELS,
    SOURCE_SCRIPT,
    SOURCE_SECTION,
    START_ALL_AT,
    START_ALL_ELEMENT,
    START_ALL_HOOK,
    START_ALL_LABEL,
    START_ALL_PATH,
    START_ALL_REFUSED,
    STATUS_NOT_STARTED,
    STATUS_READ_LIMIT_MS,
    SUMMARY_RUNNING,
    SUMMARY_SERVICES,
    TAB_COUNT_CLASS,
    TAB_DISCOVERY_LABEL,
    TAB_SERVICES_LABEL,
    TOOLBAR_CLOSE,
    TOOLBAR_ID,
    TOOLBAR_OPEN,
    TOOLBAR_STYLE,
    UNFILLED_HEADER,
    VIEWER_EMPTY,
    VIEWER_EMPTY_ELEMENT,
    VIEWER_EMPTY_ID,
    VIEWER_HEADING,
    VIEWER_HEADING_ID,
    VIEWER_ROUTE,
    WIDE_OPEN,
    WRITE_CONFIRM_LABEL,
    WRITE_METHODS,
    WRITE_UNTICKED,
    _edit_page,
    _gate,
    _listing_section,
    _page,
    _rail,
    _refused_rows,
    _source_page,
)
from portdeck.registry import (
    ADDRESS_SCHEMES,
    LABEL_CHARS,
    LABEL_MAX,
    REQUEST_DROP,
    REQUEST_DROP_PREFIXES,
    REQUEST_HEADER,
    TOKEN_HEADER,
    RegistryError,
    Service,
    _address,
    _loopback_port,
    dns_label,
    parse_registry,
)
from portdeck.settings import Settings, SettingsError, denied_pattern, resolve_settings
from portdeck.shared_reads import SharedReads

SPEC_VERSION_KEYS = ("openapi", "swagger")
SPEC_MAX_BYTES = 10 * 1024 * 1024
RELAY_MAX_BYTES = 50 * 1024 * 1024
RELAY_SLICE_BYTES = 1024
RELAY_TOO_LARGE = "upstream answer refused: {name}: it is larger than the 50 MiB limit"
RELAY_TIMED_OUT = "upstream timed out: {name}: it kept portdeck waiting longer than {seconds} s"
SPEC_FINAL_STATUS = 422
SPEC_RETRIED_CLIENT = frozenset({408, 429})
SPEC_REDIRECT_RETRIED = frozenset({304})
SPEC_REDIRECTS_MAX = 3
SPEC_REDIRECT_SHOWN = 200
SPEC_REDIRECT_REFUSED = (
    "spec unavailable for {name}: upstream answered {status}; "
    "the redirect to {target} is not followed: {why}"
)
SPEC_REDIRECT_LEAVES = "it leaves {origin}"
SPEC_REDIRECT_CREDENTIALS = "it carries a user name or password"
SPEC_REDIRECT_LIMIT = "{limit} redirects were already followed"
SPEC_REDIRECT_NO_TARGET = (
    "spec unavailable for {name}: upstream answered {status} with no redirect to follow"
)
SPEC_REDIRECT_UNREADABLE = (
    "spec unavailable for {name}: upstream answered a redirect whose Location is not an address"
)
SPEC_FETCH_TIMEOUT = 10.0
SPEC_TIMED_OUT = "spec unavailable for {name}: no answer from {address} within {seconds:g} s"
SPEC_NO_DOCUMENT = "spec unavailable for {name}: no API document is registered"
CERT_UNTRUSTED = "{name}: the certificate of {host} is not trusted"
CERT_UNTRUSTED_STATUS = SPEC_FINAL_STATUS
DEFAULT_HEADER_STATUS = SPEC_FINAL_STATUS
DEFAULT_HEADER_UNSET = (
    "environment variable {variable} is not set or is empty; set it in the environment portdeck "
    "starts in, then start portdeck again; nothing was sent"
)
DEFAULT_HEADER_ILLEGAL = (
    "environment variable {variable} holds a value that is not legal in an HTTP header; correct it "
    "in the environment portdeck starts in, then start portdeck again; nothing was sent"
)
TRUST_FILE_STATUS = SPEC_FINAL_STATUS
TRUST_FILE_REFUSED = "refused: {name}: trusted certificate file {path} {problem}; nothing was sent"
TRUST_FILE_MISSING = "was not found"
TRUST_FILE_UNREADABLE = "cannot be read"
TRUST_FILE_INVALID = "is not a PEM certificate"
REQUEST_KEEP = frozenset({"authorization", "content-type", "accept", "user-agent"})
REQUEST_KEEP_PREFIX = "accept-"
RESPONSE_DROP = frozenset(
    {"access-control-allow-origin", "access-control-allow-credentials", "content-length",
     "content-encoding", "transfer-encoding", "connection", "set-cookie",
     REFUSED_HEADER}
)
VIEWER_FILE = Path(__file__).parent / "viewer" / "standalone.js"
VIEWER_REFUSAL = "refused: the viewer is served only to the portdeck page"
HOST_REFUSAL = "refused: unexpected Host"
TYPED_VISIT_REFUSAL = (
    "refused: address opened directly in the browser; open the portdeck page instead"
)
UNKNOWN_ROUTE_REFUSAL = "refused: portdeck serves no such path"
METHOD_REFUSAL = "refused: this path does not accept that method"
VIEWER_NOTE = (
    "Requests to this service work only from the portdeck page, which adds its own "
    "per-process token to each one. A copied example request, such as a curl command, run "
    "outside the page is refused for a missing or wrong token."
)
FORWARD_NOT_RUNNING_STATUS = 409
FORWARD_NOT_RUNNING = "refused: forward for {name} is {state}: {reason}"
FORWARD_START_NOOP = "forward for {name} is already {state}; nothing to start"
FORWARD_STOP_NOOP = "no live forward for {name}: it is {state}; nothing to stop"
ADDRESS_START_NOOP = "{name} is reached at its address; nothing was started"
ADDRESS_STOP_NOOP = "{name} is reached at its address; nothing was stopped"
START_ALL_STARTED = "started"
START_ALL_SKIPPED = "skipped"
START_ALL_OUTCOMES = (START_ALL_STARTED, START_ALL_SKIPPED, START_ALL_REFUSED)
SPEC_REMEDY_SERVE = "is portdeck forward running?"
SPEC_REMEDY_UP = f"see the row's forward state; press start if it shows {FORWARD_MARK_OFF}"
ADD_REFUSED_STATUS = {
    writer.REFUSED_INVALID: 422, writer.REFUSED_PROOF: 409, writer.REFUSED_CHANGED: 409
}
EDIT_BODY_INVALID = (
    "body must be a JSON object with a name string and a values object of text, whole numbers "
    "or true/false"
)
EDIT_REFUSED_STATUS = {
    services_rewrite.REFUSED_INVALID: 422,
    services_rewrite.REFUSED_PROOF: 409,
    services_rewrite.REFUSED_CHANGED: 409,
    services_rewrite.REFUSED_UNCONFIRMED: 422,
    services_rewrite.REFUSED_UNKNOWN: 404,
}
REMOVE_BODY_INVALID = "body must be a JSON object with a name string"
ONE_PRESS_ADD_SETTING = "PORTDECK_PAGE_ADD_SERVICE"
ONE_PRESS_PROBING_OFF = (
    f"refused: probing listed services is off; it needs {ONE_PRESS_PROBE_SETTING} on"
)
ONE_PRESS_INVALID = (
    "refused: invalid: body must be a JSON object with a non-empty selected list of "
    "{context, namespace, service} objects"
)
ONE_PRESS_TWICE = "refused: invalid: a listed service is selected more than once"
ONE_PRESS_CHANGED = "the services file changed since the listing was read; list again"
ONE_PRESS_NAME_TAKEN = "{name}, {name}-{namespace} and {name}-{namespace}-{context} are all taken"
DISCOVERY_NOT_ALLOWED = "refused: context is not on the discovery allow-list"
DISCOVERY_DENIED = "refused: context matches the deny-list"
DISCOVERY_BAD_NAMESPACE = "refused: namespace is not a valid Kubernetes name"
DISCOVERY_NAMESPACE_NEEDED = "refused: enter a namespace"
LISTING_NO_NAMESPACE = "namespace does not exist"
LISTING_NAMESPACE_NEEDED = "enter a namespace"
DISCOVERY_NO_NAMESPACE = 'namespace "{namespace}" does not exist'
NAMESPACES_FORBIDDEN = "kubectl was forbidden to list namespaces"
NAMESPACES_REFUSED = (
    "refused: the cluster did not allow listing namespaces in this context; type the namespace"
)
CONTEXT_BODY_INVALID = "refused: invalid: body must be a JSON object with a context string"
CONTEXT_UNKNOWN = "refused: context is not one kubectl knows on this machine"
READINESS_READY = "ready"
READINESS_NO_READY_PODS = "no-ready-pods"
READINESS_HEADLESS = "headless"
READINESS_STATES = (READINESS_READY, READINESS_NO_READY_PODS, READINESS_HEADLESS)
PROBE_ROUTE = "/probe/{service}"
PROBE_PATHS = (
    "/openapi.json",
    "/docs/openapi.json",
    "/api/openapi.json",
    "/v3/api-docs",
    "/v2/api-docs",
    "/swagger.json",
    "/swagger/v1/swagger.json",
    "/api-docs",
    "/api-json",
    "/docs-json",
    "/openapi/v1.json",
    "/swagger/doc.json",
)
PROBE_TIMEOUT = 5.0
LISTED_PROBE_PATH = "/discovery/probe"
LISTED_BAD_SERVICE = "refused: service name is not a valid Kubernetes name"
ADDRESS_REFUSED_STATUS = 502
ADDRESS_REFUSED = "refused: {name} is not answering at {address}"
LISTENING_FAILED_STATUS = 502
ADDRESS_CHECK_LIMIT = 20
ADDRESS_OWN = "address is portdeck's own dashboard"
ADDRESS_NAME_FALLBACK = "service"
ADDRESS_RESULT_KEYS = (
    "address", "state", "path", "title", "version", "name", "registered", "reason"
)
ADDRESS_CHECK_INVALID = (
    f"refused: {writer.REFUSED_INVALID}: body must be a JSON object with an addresses list "
    f"of 1 to {ADDRESS_CHECK_LIMIT} strings"
)
REQUEST_LINE = "request {at} {method} {path} {status} {ms}ms"
REQUEST_NO_STATUS = 500
QUIET_REQUESTS = frozenset({("GET", "/status")})


SERVICE_KINDS = frozenset({"service", "services", "svc"})
PROBE_ALL_LIMIT = 4
ADD_ENTRIES_INVALID = "entries must be a non-empty list of entry objects"


FILL_TARGET_PREFIX = "service/"


class RequestLog:
    """Wraps the app: one line per HTTP request, written when it ends, carrying its local start
    time, method, path, status and duration. The path is the ASGI path alone; the query string
    is never read. A successful status poll, a GET of /status that answers 2xx without raising,
    writes no line."""

    def __init__(
        self,
        app,
        emit: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ):
        self.app, self.emit, self.clock, self.now = app, emit, clock, now

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        at = self.now()
        start = self.clock()
        status = REQUEST_NO_STATUS
        started = False

        async def sending(message):
            nonlocal status, started
            if message["type"] == "http.response.start" and not started:
                started = True
                status = message["status"]
            await send(message)

        raised = True
        try:
            await self.app(scope, receive, sending)
            raised = False
        finally:
            quiet = (scope["method"], scope["path"]) in QUIET_REQUESTS and 200 <= status < 300
            if raised or not quiet:
                ms = (self.clock() - start) * 1000
                self.emit(
                    REQUEST_LINE.format(
                        at=at.isoformat(timespec="milliseconds"),
                        method=scope["method"],
                        path=scope["path"],
                        status=status,
                        ms=f"{ms:.1f}",
                    )
                )


def _refuse(status: int, reason: str) -> PlainTextResponse:
    return PlainTextResponse(reason, status_code=status, headers={REFUSED_HEADER: "1"})


def _host_refusal(host: str | None, port: int) -> PlainTextResponse:
    """The Host refusal; localhost at the dashboard's own port is also told the address to open."""
    if host == f"localhost:{port}":
        return _refuse(403, f"{HOST_REFUSAL}; open http://{LOOPBACK_HOST}:{port}/")
    return _refuse(403, HOST_REFUSAL)


def _outbound_headers(headers: Headers) -> list[tuple[str, str]]:
    """The request headers the relay sends on, in order, matched case-insensitively.

    A name in REQUEST_DROP, starting with a REQUEST_DROP_PREFIXES entry, or listed in a Connection
    header is removed; a Connection listing never removes a REQUEST_KEEP or accept-* name.
    """
    listed = {
        part.strip().lower()
        for key, value in headers.items()
        if key.lower() == "connection"
        for part in value.split(",")
    }
    listed = {
        name for name in listed
        if name not in REQUEST_KEEP and not name.startswith(REQUEST_KEEP_PREFIX)
    }
    return [
        (key, value)
        for key, value in headers.items()
        if (name := key.lower()) not in REQUEST_DROP
        and name not in listed
        and not name.startswith(REQUEST_DROP_PREFIXES)
    ]


def _with_default_header(
    service: Service, typed: list[tuple[str, str]]
) -> list[tuple[str, str]] | str:
    """The headers to send, or the one-line problem, which never holds the value.

    The variable is read at send time. A blank value or a bare Bearer is what the viewer sends for
    an unfilled credential field and does not count as typed.
    """
    if service.default_header is None:
        return typed
    name = service.default_header.lower()
    if any(k.lower() == name and v.strip().lower() not in UNFILLED_HEADER for k, v in typed):
        return typed
    value = os.environ.get(service.default_header_env)
    if not value:
        return DEFAULT_HEADER_UNSET.format(variable=service.default_header_env)
    if value != value.strip() or any(not " " <= c <= "~" for c in value):
        return DEFAULT_HEADER_ILLEGAL.format(variable=service.default_header_env)
    return [(k, v) for k, v in typed if k.lower() != name] + [(service.default_header, value)]


def _trust_context(path: Path) -> ssl.SSLContext | str:
    """httpx's own default context, verification and host name check on, with the PEM certificates
    in path added to its authorities; or the problem with the file. Read afresh on every call."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return TRUST_FILE_MISSING
    except OSError:
        return TRUST_FILE_UNREADABLE
    context = httpx.create_ssl_context(trust_env=False)
    try:
        context.load_verify_locations(cadata=data.decode("ascii", "ignore"))
    except (ssl.SSLError, ValueError):
        return TRUST_FILE_INVALID
    return context


async def _service_trust(service: Service) -> dict[str, ssl.SSLContext] | Response:
    """The extra client arguments for a connection to this service alone: none when it names no
    certificate file, else its own context; or the one-line refusal naming the file."""
    path = service.trusted_certificate_file
    if path is None:
        return {}
    context = await asyncio.to_thread(_trust_context, path)
    if isinstance(context, str):
        return _refuse(
            TRUST_FILE_STATUS,
            TRUST_FILE_REFUSED.format(name=service.name, path=path, problem=context),
        )
    return {"verify": context}


def _wire_path(raw_path: object, name: str, path: str) -> str:
    """The relayed path as received, still percent-encoded; the decoded path when the received
    path does not split into the same service and path."""
    if type(raw_path) is bytes and raw_path.startswith(b"/proxy/"):
        head, slash, rest = raw_path[len(b"/proxy/"):].decode("latin-1").partition("/")
        if slash and unquote(head) == name and unquote(rest) == path:
            return rest
    return path


def _upstream(service: Service) -> tuple[str, str]:
    """The base a relay or spec fetch joins its path to, and the place its error lines name: an
    address service's address with trailing '/' removed and the address itself, else
    http://127.0.0.1:<localPort> and 127.0.0.1:<localPort>."""
    if service.address is not None:
        return service.address.rstrip("/"), service.address
    where = f"{LOOPBACK_HOST}:{service.local_port}"
    return f"http://{where}", where


def _untrusted_certificate(error: BaseException) -> bool:
    """True when a certificate-verification error sits anywhere in error's __cause__/__context__
    chain; each exception is visited once, so a cycle ends the walk."""
    seen: set[int] = set()
    pending: list[BaseException] = [error]
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        pending.extend(e for e in (current.__cause__, current.__context__) if e is not None)
    return False


def _read_spec(name: str, content: bytes, source: str) -> dict | Response:
    """The API document in content, JSON or YAML, or its refusal: one validation for the spec
    route's two sources and the probe."""
    if len(content) > SPEC_MAX_BYTES:
        return _refuse(
            413,
            f"spec unavailable for {name}: {source} is larger than {SPEC_MAX_BYTES} bytes",
        )
    try:
        document = read_document(content, SPEC_MAX_BYTES)
    except DocumentError as error:
        return _refuse(
            413 if isinstance(error, DocumentTooLarge) else SPEC_FINAL_STATUS,
            f"spec unavailable for {name}: {source} {error}",
        )
    if not (
        type(document) is dict
        and any(type(document.get(k)) is str and document.get(k) for k in SPEC_VERSION_KEYS)
    ):
        return _refuse(
            SPEC_FINAL_STATUS,
            f"spec unavailable for {name}: "
            "the document declares no openapi or swagger version",
        )
    return document


def _base_path(document: dict, location: httpx.URL, base: str) -> str:
    """The path the viewer adds to the service's proxy address: that of the document's first
    server, resolved against location, or its Swagger 2 basePath, with no trailing '/' and less
    any path base already carries. Blank when the document declares none or one that cannot be
    used; its scheme, host and port are never used."""
    if type(document.get("swagger")) is str:
        declared = document.get("basePath")
        if type(declared) is str:
            declared = "/" + declared.lstrip("/")
    else:
        servers = document.get("servers")
        first = servers[0] if type(servers) is list and servers else None
        first = first if type(first) is dict else {}
        declared = first.get("url")
        variables = first.get("variables")
        if type(declared) is str and type(variables) is dict:
            for key, variable in variables.items():
                default = variable.get("default") if type(variable) is dict else None
                if type(default) is str:
                    declared = declared.replace("{" + key + "}", default)
    if type(declared) is not str or not declared or "{" in declared:
        return ""
    try:
        path = urlsplit(str(location.join(declared))).path.rstrip("/")
    except (httpx.InvalidURL, ValueError):
        return ""
    if (
        not path.startswith("/")
        or "//" in path
        or "\\" in path
        or any(unquote(part) in {".", ".."} for part in path.split("/"))
    ):
        return ""
    own = urlsplit(str(httpx.URL(base))).path.rstrip("/")
    return path[len(own):] if (path + "/").startswith(own + "/") else path


def _spec_document(
    name: str, content: bytes, source: str, location: httpx.URL, base: str
) -> Response:
    """The spec answer for a fetched or local document, always handed on as JSON, with
    _base_path of the document in BASE_PATH_HEADER."""
    document = _read_spec(name, content, source)
    if isinstance(document, Response):
        return document
    return Response(
        content=_viewer_document(document),
        media_type="application/json",
        headers={
            "Cache-Control": "no-store", BASE_PATH_HEADER: _base_path(document, location, base)
        },
    )


def _viewer_document(document: dict) -> bytes:
    """The copy of a valid document handed to the viewer: VIEWER_NOTE leads info.description,
    and any existing non-empty description follows it unchanged."""
    info = document.get("info")
    info = info if type(info) is dict else {}
    description = info.get("description")
    if type(description) is str and description:
        note = VIEWER_NOTE + "\n\n" + description
    else:
        note = VIEWER_NOTE
    return json.dumps({**document, "info": {**info, "description": note}}).encode()


def _spec_redirect(
    name: str, base: str, upstream: httpx.Response, followed: int
) -> httpx.URL | Response:
    """The URL a document redirect is followed to, on base's own scheme, host and port and within
    SPEC_REDIRECTS_MAX, or its one-line final refusal. The line names the target without any user
    name, password, query or fragment, still percent-encoded and cut to SPEC_REDIRECT_SHOWN."""
    status = upstream.status_code
    if upstream.next_request is None:
        return _refuse(SPEC_FINAL_STATUS, SPEC_REDIRECT_NO_TARGET.format(name=name, status=status))
    target = upstream.next_request.url
    own = httpx.URL(base)
    if (target.scheme, target.host, target.port) != (own.scheme, own.host, own.port):
        why = SPEC_REDIRECT_LEAVES.format(origin=f"{own.scheme}://{own.netloc.decode('ascii')}")
    elif target.userinfo:
        why = SPEC_REDIRECT_CREDENTIALS
    elif followed >= SPEC_REDIRECTS_MAX:
        why = SPEC_REDIRECT_LIMIT.format(limit=SPEC_REDIRECTS_MAX)
    else:
        return target
    place = target.netloc + target.raw_path.split(b"?", 1)[0]
    shown = f"{target.scheme}://{place.decode('ascii')}"[:SPEC_REDIRECT_SHOWN]
    return _refuse(
        SPEC_FINAL_STATUS,
        SPEC_REDIRECT_REFUSED.format(name=name, status=status, target=shown, why=why),
    )


async def _read_capped(upstream: httpx.Response) -> bytes:
    """The body up to one byte past SPEC_MAX_BYTES, so an oversized one is seen and not read on."""
    content = bytearray()
    async for chunk in upstream.aiter_bytes():
        content += chunk
        if len(content) > SPEC_MAX_BYTES:
            break
    return bytes(content)


async def _sliced(pieces: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """The same bytes in slices of at most RELAY_SLICE_BYTES, so one slice decodes to little."""
    async for piece in pieces:
        for at in range(0, len(piece), RELAY_SLICE_BYTES):
            yield piece[at : at + RELAY_SLICE_BYTES]


async def _read_relayed(upstream: httpx.Response) -> bytes | None:
    """The decoded body, or None as soon as it passes RELAY_MAX_BYTES; the rest is not read.
    Each content coding is undone by httpx on its own, last applied first, from small slices."""
    pieces = aiter(upstream.stream)
    for coding in reversed(upstream.headers.get_list("content-encoding", split_commas=True)):
        pieces = httpx.Response(
            200, headers={"content-encoding": coding}, content=_sliced(pieces)
        ).aiter_bytes()
    content = bytearray()
    async for piece in pieces:
        content += piece
        if len(content) > RELAY_MAX_BYTES:
            return None
    return bytes(content)


async def _probe_path(
    client: httpx.AsyncClient, name: str, url: str, path: str, certificate: bool = False
) -> dict | None:
    """One PROBE_PATHS entry's outcome: a deciding state, web-page for 2xx HTML, or None to fall
    through to the next path."""
    try:
        async with client.stream("GET", url) as upstream:
            if not 200 <= upstream.status_code < 300:
                return None
            media = upstream.headers.get("content-type", "").split(";", 1)[0]
            if media.strip().lower() == "text/html":
                return {"state": PROBE_WEB_PAGE}
            content = await _read_capped(upstream)
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        if certificate and _untrusted_certificate(error):
            return {"state": ADDRESS_UNTRUSTED}
        return {"state": PROBE_REFUSED}
    except httpx.TimeoutException:
        return {"state": PROBE_TIMED_OUT}
    except httpx.TransportError:
        return {"state": PROBE_NOT_HTTP}
    document = await asyncio.to_thread(_read_spec, name, content, "the response")
    if isinstance(document, Response):
        return None
    info = document.get("info")
    info = info if type(info) is dict else {}
    return {
        "state": PROBE_FOUND,
        "path": path,
        "title": info.get("title") if type(info.get("title")) is str else None,
        "version": info.get("version") if type(info.get("version")) is str else None,
    }


async def _probe(
    name: str,
    port: int | None,
    transport: httpx.AsyncBaseTransport | None,
    base: str | None = None,
    *,
    certificate: bool = False,
    trust: Mapping[str, ssl.SSLContext] | None = None,
) -> dict:
    """One result state for the forward on the local port, or at base when given (an address
    service's address with trailing '/' removed): every PROBE_PATHS entry is asked at once, and
    the earliest in that order that finds a document or fails decides. trust is _service_trust's
    answer for a registered service."""
    origin = f"http://{LOOPBACK_HOST}:{port}" if base is None else base
    web_page = False
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=PROBE_TIMEOUT,
        **(trust or {}),
    ) as client:
        tasks = [
            asyncio.create_task(
                _probe_path(client, name, f"{origin}{path}", path, certificate)
            )
            for path in PROBE_PATHS
        ]
        try:
            for task in tasks:
                outcome = await task
                if outcome is None:
                    continue
                if outcome["state"] == PROBE_WEB_PAGE:
                    web_page = True
                    continue
                return outcome
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    return {"state": PROBE_WEB_PAGE if web_page else PROBE_NO_DOCUMENT}


def _complete_address(text: str) -> str:
    """The typed text as an address: a bare port is a loopback address, no scheme gets http://."""
    t = text.strip()
    if t and t.isascii() and t.isdigit():
        return f"http://{LOOPBACK_HOST}:{t}"
    if "://" not in t:
        return "http://" + t
    return t


def _vet_address(number: int, address: str, own_port: int) -> str | None:
    """The reason the services file's address rules, or the dashboard's own port, refuse
    address; None when it may be asked. The reason never repeats the address."""
    label = f"address {number}"
    try:
        _address(label, address)
    except RegistryError as error:
        return str(error).removeprefix(f"service {label}: ")
    if _loopback_port(address) == own_port:
        return ADDRESS_OWN
    return None


def _slug(text: str) -> str:
    """text as a DNS label candidate: lowercase, other characters as single '-', cut to
    LABEL_MAX; '' when nothing usable is left."""
    mapped = "".join(c if c in LABEL_CHARS else "-" for c in text.lower())
    while "--" in mapped:
        mapped = mapped.replace("--", "-")
    return mapped.strip("-")[:LABEL_MAX].rstrip("-")


async def check_addresses(
    typed: list[str],
    services: tuple[Service, ...],
    own_port: int,
    transport: httpx.AsyncBaseTransport | None,
) -> list[dict]:
    """One result per typed unregistered address, in order: completed, vetted by the services
    file's address rules, probed at PROBE_PATHS, and named."""
    if len(typed) > ADDRESS_CHECK_LIMIT:
        raise ValueError(ADDRESS_CHECK_INVALID)
    limit = asyncio.Semaphore(PROBE_ALL_LIMIT)
    registered = {s.address.rstrip("/") for s in services if s.address is not None}

    async def one(number: int, text: str) -> dict:
        completed = _complete_address(text)
        reason = _vet_address(number, completed, own_port)
        if reason is not None:
            return dict(
                zip(
                    ADDRESS_RESULT_KEYS,
                    (None, ADDRESS_INVALID, None, None, None, None, False, reason),
                    strict=True,
                )
            )
        async with limit:
            outcome = await _probe(
                completed, None, transport, completed.rstrip("/"), certificate=True
            )
        found = (outcome.get("path"), outcome.get("title"), outcome.get("version"))
        known = completed.rstrip("/") in registered
        values = (completed, outcome["state"], *found, None, known, None)
        return dict(zip(ADDRESS_RESULT_KEYS, values, strict=True))

    results = list(
        await asyncio.gather(*(one(n, text) for n, text in enumerate(typed, start=1)))
    )
    taken = {s.name for s in services}
    for result in results:
        if result["state"] not in ONE_PRESS_ADDABLE:
            continue
        base = _slug(result["title"]) if result["title"] else ""
        if not base:
            parts = urlsplit(result["address"])
            port = parts.port if parts.port is not None else ADDRESS_SCHEMES[parts.scheme]
            base = _slug(f"{parts.hostname}-{port}")
        if not base:
            base = ADDRESS_NAME_FALLBACK
        n = 1
        candidate = base
        while candidate in taken:
            n += 1
            candidate = base[: LABEL_MAX - len(f"-{n}")].rstrip("-") + f"-{n}"
        result["name"] = candidate
        taken.add(candidate)
    return results


def _registered_names(
    services: tuple[Service, ...], context: str, namespace: str
) -> frozenset[str]:
    """The Kubernetes service names that registered services target in this context and namespace."""
    names = set()
    for service in services:
        if service.target is None:
            continue
        kind, _, name = service.target.partition("/")
        if service.context == context and service.namespace == namespace and kind in SERVICE_KINDS:
            names.add(name)
    return frozenset(names)


def _csp_hash(text: str) -> str:
    """The CSP source naming one inline block's text by its sha256 hash."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def _inline_blocks(body: str, tag: str) -> list[str]:
    """The text of every <tag ...>...</tag> block in body whose opening tag has no src, in order."""
    blocks = []
    start = body.find("<" + tag)
    while start != -1:
        opened = body.index(">", start) + 1
        closed = body.index("</" + tag + ">", opened)
        if " src=" not in body[start:opened]:
            blocks.append(body[opened:closed])
        start = body.find("<" + tag, closed)
    return blocks


def _page_policy(body: str) -> str:
    """The enforcing Content-Security-Policy for one served page body: its own origin alone,
    'unsafe-inline' for styles with no style hash or nonce, and the hash of each of the body's own
    inline script blocks."""
    scripts = " ".join(dict.fromkeys(_csp_hash(b) for b in _inline_blocks(body, "script")))
    return "; ".join((
        "default-src 'self'",
        f"script-src 'self' {scripts}",
        "style-src 'self' 'unsafe-inline'",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    ))


def build_app(
    services: tuple[Service, ...],
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
    live: Callable[[], Mapping] | None = None,
    page_forward: tuple[Callable[[Service], object], Callable[[Service], object]] | None = None,
    services_file: Path | None = None,
    list_services: Callable[[str, str], tuple[str, ...] | str] | None = None,
    read_readiness: Callable[[str, str, tuple[str, ...]], tuple[str, ...]] | None = None,
    spec_probe: bool = False,
    listed_forward: Callable[[str, str, str], AbstractContextManager] | None = None,
    request_log: Callable[[str], None] | None = None,
    drop_removed: Callable[[Service], object] | None = None,
    list_namespaces: Callable[[str], tuple[str, ...] | str] | None = None,
    listening: Callable[
        [int, tuple[Service, ...]], tuple[tuple[int, str], ...] | str
    ] | None = None,
    address_check: Callable[[Service], object] | None = None,
    address_states: Callable[[], Mapping] | None = None,
    end_forward: Callable[[Service], object] | None = None,
    list_contexts: Callable[[], tuple[str, ...] | str] | None = None,
    read_allow_list: Callable[[tuple[str, ...]], tuple[str, ...]] | None = None,
) -> Starlette:
    """The app serving the page at /, relaying /proxy/{service}/{path} and fetching
    /spec/{service} from 127.0.0.1. It also reports each forward's live state at /status.
    With settings.page_forward on and page_forward given, it also serves
    POST /forward/{service}/start and /stop, and the page shows one start or stop button per row.
    With settings.page_add_service on and services_file given, it also serves POST /services/preview
    and /services/add, which preview and append one entry, read-only by default; the page shows their form.
    It also serves GET /services/{service}/settings: one registered service's kind and editable
    settings, read from the held registry, with no kubectl call and no upstream request.
    It also serves POST /services/edit/preview and /services/edit/apply: one named entry's
    previewed change and its guarded rewrite through services_rewrite, saving a copy first.
    A body with an entries list previews or appends several entries together, all or nothing.
    An appended service joins the app's services at once; nothing starts its forward.
    With list_services given, and settings.discovery_contexts non-empty or read_allow_list given,
    it also serves GET /discovery/services, which lists one namespace's service names in one
    allowed context. With read_allow_list given, the allow list is read through it again, given
    the list last in force, on each page load and each discovery request that names or marks a
    context; an empty list refuses every context.
    With read_readiness also given, each listed name is answered with its readiness, read once for
    the whole namespace.
    With list_namespaces also given, it also serves GET /discovery/namespaces, which lists one
    allowed context's namespace names, and the listing view offers them as namespace choices.
    With list_contexts given, whatever settings.discovery_contexts holds, it also serves
    GET /discovery/contexts: each kubectl context name with one mark, allowed, refused or neither.
    With list_contexts and read_allow_list both given, it also serves POST
    /discovery/contexts/preview and /discovery/contexts/apply, which preview and then write, through
    settings_rewrite and only with the preview's proof, one known and not denied context name added
    to the allow list in the settings file.
    With the listing served too, the page shows the contexts section and the listing view, an empty
    allow list included.
    With settings.page_discovery on and spec_probe true, it also serves POST /probe/{service}.
    With the probe served, it also serves POST /discovery/addresses, the typed address check.
    With the probe served and listening given, it also serves GET /discovery/listening: the
    loopback TCP listeners and their process names, from one lsof run, or 502 and one fixed line.
    With the listing and the probe both served and listed_forward given, it also serves
    POST /discovery/probe, which probes one listed service over a short-lived forward.
    With the listing served and listed_forward given, it also serves POST /discovery/add, which
    probes selected listed services PROBE_ALL_LIMIT at a time and appends every addable one at once.
    With the listing served, the page also shows its listing view; with POST /discovery/probe
    also served, each unregistered listed row carries a checkbox and one button presses
    POST /discovery/add for the ticked rows.
    With request_log given, every HTTP request is written once through it, by RequestLog,
    except a successful status poll (GET /status answering 2xx), which writes no line.
    With drop_removed and services_file given, each page, status or per-service request first
    re-reads the file; a held service it no longer names leaves the app and goes to
    drop_removed once.
    With live given and settings.refuse_not_forwarded on, a not-running row on the page shows its
    forward state in place of load again; an address row keeps load again in every state.
    settings.up_end_leftovers reaches every page render. With address_check given, each page
    load first checks every held address service once, all at once, off the event loop; a
    /status read never checks one. A successful /services/add checks each address service it
    joined the same way before it answers. With address_states given and live not given, /status
    reports each address service's last checked state from it; nothing else reads it.
    A successful edit apply replaces the held entry of that name with the file's new one at once,
    under its new name when the edit renames it, and the old name is then unknown;
    with end_forward given, a Kubernetes service whose name, remotePort or localPort changed and
    whose
    forward is starting, running or retrying goes to end_forward once. A refused apply changes
    nothing held. It also serves POST /services/remove/preview and /services/remove/apply, under
    the same switch and request checks as the edit routes: one named entry's outgoing text and
    proof, then its guarded cut through services_rewrite, saving a copy first; a removed service
    leaves the app at once and, with end_forward given, a Kubernetes service whose forward is
    starting, running or retrying goes to end_forward once. Every call the relay sends is kept
    per service, in memory only, in app.state.call_history, a CallHistory that starts empty; a
    service that leaves the app takes its calls with it. GET /calls/{service} always answers one
    service's kept calls, newest first, each as its method, path, query, body, exact, status
    and answered alone; the page's recent calls view reads it and sends a chosen call again
    through /proxy. It always serves GET /viewer/standalone.js, the packaged viewer build, to the
    page's own same-origin requests only; the page loads its viewer from there."""
    token = secrets.token_urlsafe(32)
    own_host = f"{LOOPBACK_HOST}:{settings.port}"
    by_name = {s.name: s for s in services}
    page_controls = settings.page_forward and page_forward is not None
    spec_remedy = SPEC_REMEDY_UP if page_controls else SPEC_REMEDY_SERVE
    page_add = settings.page_add_service and services_file is not None
    discovery_on = list_services is not None and (
        bool(settings.discovery_contexts) or read_allow_list is not None
    )
    namespaces_on = discovery_on and list_namespaces is not None
    contexts_on = discovery_on and list_contexts is not None and read_allow_list is not None
    listing = settings.discovery_contexts if discovery_on else ()
    probe_on = settings.page_discovery and spec_probe
    listening_on = probe_on and listening is not None
    listed_on = discovery_on and probe_on and listed_forward is not None
    gated = live is not None
    refusing = gated and settings.refuse_not_forwarded
    page = _page(
        token, services, own_host, listing=listing, add=page_add, probe=listed_on, gated=gated,
        refusing=refusing,
        end_leftovers=settings.up_end_leftovers, namespaces=namespaces_on, local_ports=listening_on, contexts=contexts_on,
    )
    in_force = settings.discovery_contexts
    reading = threading.Lock()

    def allow_list() -> tuple[str, ...]:
        """The allow list now in force, read again when a reader was given."""
        nonlocal in_force
        if read_allow_list is None:
            return in_force
        with reading:
            in_force = read_allow_list(in_force)
            return in_force

    joining = threading.Lock()
    history = CallHistory()
    seen: bytes | None = None
    dropping = drop_removed is not None and services_file is not None

    def drop_gone() -> None:
        """Drops each held service the services file no longer names, then passes each one to
        drop_removed once; an unreadable, blank or invalid file keeps every service.
        The file is read under the lock, so a service added from the page is never dropped."""
        nonlocal services, by_name, page, seen
        if not dropping:
            return
        with joining:
            try:
                data = services_file.read_bytes()
            except OSError:
                return
            if data == seen:
                return
            seen = data
            if not data.strip():
                return
            try:
                named = {s.name for s in parse_registry(data, services_file)}
            except RegistryError:
                return
            gone = tuple(s for s in services if s.name not in named)
            if not gone:
                return
            services = tuple(s for s in services if s.name in named)
            by_name = {s.name: s for s in services}
            for service in gone:
                history.drop(service.name)
            page = _page(
                token, services, own_host, listing=listing, add=page_add, probe=listed_on,
                gated=gated, refusing=refusing, end_leftovers=settings.up_end_leftovers,
                namespaces=namespaces_on, local_ports=listening_on, contexts=contexts_on,
            )
        for service in gone:
            drop_removed(service)

    async def check_each(chosen: tuple[Service, ...]) -> None:
        """One address_check of each address service in chosen, all at once, off the event loop;
        a check that raises leaves only its own service's state unread."""
        if address_check is not None:
            await asyncio.gather(
                *(asyncio.to_thread(address_check, s) for s in chosen if s.address is not None),
                return_exceptions=True,
            )

    async def root(request: Request) -> Response:
        if request.client is None or request.client.host != LOOPBACK_HOST:
            return _refuse(403, "refused: client is not loopback")
        if request.headers.get("host") != own_host:
            return _host_refusal(request.headers.get("host"), settings.port)
        site = request.headers.get("sec-fetch-site")
        if site is not None and site not in {"same-origin", "none"}:
            return _refuse(403, "refused: cross-site request")
        drop_gone()
        await check_each(services)
        body = page
        if page_controls or read_allow_list is not None:
            states = (live() if live is not None else {}) if page_controls else None
            body = _page(
                token, services, own_host, states,
                listing=allow_list() if discovery_on else (), add=page_add, probe=listed_on,
                gated=gated, refusing=refusing,
                end_leftovers=settings.up_end_leftovers, namespaces=namespaces_on,
                local_ports=listening_on, contexts=contexts_on,
            )
        return HTMLResponse(
            body,
            headers={"Cache-Control": "no-store", "Content-Security-Policy": _page_policy(body)},
        )

    def check_origin(request: Request) -> Response | None:
        """The client, Host and Sec-Fetch-Site checks shared by check and viewer."""
        headers = request.headers
        if request.client is None or request.client.host != LOOPBACK_HOST:
            return _refuse(403, "refused: client is not loopback")
        if headers.get("host") != own_host:
            return _host_refusal(headers.get("host"), settings.port)
        site = headers.get("sec-fetch-site")
        if site == "none":
            return _refuse(403, TYPED_VISIT_REFUSAL)
        if site is not None and site != "same-origin":
            return _refuse(403, "refused: cross-site request")
        return None

    def check(request: Request) -> Response | None:
        """The per-request checks shared by admit and status; None when the request passes."""
        refused = check_origin(request)
        if refused is not None:
            return refused
        headers = request.headers
        method = request.method
        if method != "GET" and headers.get(REQUEST_HEADER) != "1":
            return _refuse(403, f"refused: missing {REQUEST_HEADER} header")
        presented = headers.get(TOKEN_HEADER, "").encode("latin-1")
        if not secrets.compare_digest(presented, token.encode("ascii")):
            return _refuse(403, "refused: missing or wrong token")
        return None

    def viewer(request: Request) -> Response:
        """The packaged viewer build, for the page's own requests only. A script tag cannot carry
        the token, so Sec-Fetch-Site must be present and same-origin."""
        refused = check_origin(request)
        if refused is not None:
            return refused
        headers = request.headers
        if headers.get("sec-fetch-site") is None or headers.get("origin") not in {
            None,
            f"http://{own_host}",
        }:
            return _refuse(403, VIEWER_REFUSAL)
        return FileResponse(
            VIEWER_FILE, media_type="text/javascript", headers={"Cache-Control": "no-store"}
        )

    def resolve(request: Request) -> Service | Response:
        """The registered, allowed service the request names, or the refusal."""
        drop_gone()
        name = request.path_params["service"]
        if name not in by_name:
            return _refuse(404, f"unknown service: {name}")
        service = by_name[name]
        if service.address is not None:
            return service
        pattern = denied_pattern(service.context, settings.context_deny)
        if pattern is not None:
            return _refuse(
                403,
                f"refused: context {service.context} of {name} matches deny pattern {pattern!r}",
            )
        return service

    def admit(request: Request) -> Service | Response:
        """The service a request may reach, or the refusal; the one admission for relay and spec."""
        refused = check(request)
        if refused is not None:
            return refused
        resolved = resolve(request)
        if isinstance(resolved, Response):
            return resolved
        if resolved.read_only and request.method not in READ_ONLY_METHODS:
            return _refuse(405, f"refused: {resolved.name} is read-only")
        if resolved.address is not None and address_check is not None:
            return resolved
        if settings.refuse_not_forwarded and live is not None:
            current = live().get(resolved.name)
            state = STATUS_NOT_STARTED if current is None else current.state
            if state != CATALOG_RUNNING:
                reason = REASON_NOT_STARTED if current is None else current.reason
                return _refuse(
                    FORWARD_NOT_RUNNING_STATUS,
                    FORWARD_NOT_RUNNING.format(name=resolved.name, state=state, reason=reason),
                )
        return resolved

    async def admit_answering(
        request: Request,
    ) -> tuple[Service, dict[str, ssl.SSLContext]] | Response:
        """admit, then for an address service one on-demand address_check of that service
        only, off the event loop; not running is refused in one line naming the address. The
        service comes with its _service_trust; a bad certificate file is refused before any
        connection."""
        admitted = admit(request)
        if isinstance(admitted, Response):
            return admitted
        trust = await _service_trust(admitted)
        if isinstance(trust, Response):
            return trust
        if admitted.address is None or address_check is None:
            return admitted, trust
        outcome = await asyncio.to_thread(address_check, admitted)
        if outcome.state != CATALOG_RUNNING:
            return _refuse(
                ADDRESS_REFUSED_STATUS,
                ADDRESS_REFUSED.format(name=admitted.name, address=admitted.address),
            )
        return admitted, trust

    async def relay(request: Request) -> Response:
        admitted = await admit_answering(request)
        if isinstance(admitted, Response):
            return admitted
        service, trust = admitted
        name = service.name
        headers = request.headers
        method = request.method
        path = _wire_path(request.scope.get("raw_path"), name, request.path_params["path"])
        url = f"{_upstream(service)[0]}/{path}"
        query = request.url.query
        if query:
            url += "?" + query
        forwarded = _with_default_header(service, _outbound_headers(headers))
        if isinstance(forwarded, str):
            return _refuse(DEFAULT_HEADER_STATUS, f"refused: {name}: {forwarded}")
        body = await request.body()

        def record(status: int, answered: bool) -> None:
            """Keeps this sent call, unless its service left the app while the call ran."""
            with joining:
                if name in by_name:
                    history.record(name, method, f"/{path}", query, body, status, answered)

        async with httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False,
            timeout=service.call_wait_seconds, **trust,
        ) as client:
            del client.headers["connection"]
            try:
                async with client.stream(
                    method, url, content=body, headers=forwarded
                ) as upstream:
                    content = await _read_relayed(upstream)
            except httpx.TransportError as error:
                if _untrusted_certificate(error):
                    host = urlsplit(_upstream(service)[0]).hostname
                    record(CERT_UNTRUSTED_STATUS, False)
                    return _refuse(
                        CERT_UNTRUSTED_STATUS,
                        "upstream unreachable: " + CERT_UNTRUSTED.format(name=name, host=host),
                    )
                record(502, False)
                if isinstance(error, (httpx.ReadTimeout, httpx.WriteTimeout)):
                    return _refuse(
                        502,
                        RELAY_TIMED_OUT.format(name=name, seconds=service.call_wait_seconds),
                    )
                return _refuse(502, f"upstream unreachable: {name}")
        if content is None:
            record(502, False)
            return _refuse(502, RELAY_TOO_LARGE.format(name=name))
        record(upstream.status_code, True)
        response = Response(content=content, status_code=upstream.status_code)
        for key, value in upstream.headers.multi_items():
            if key.lower() not in RESPONSE_DROP:
                response.headers.append(key, value)
        return response

    async def spec(request: Request) -> Response:
        admitted = await admit_answering(request)
        if isinstance(admitted, Response):
            return admitted
        service, trust = admitted
        name = service.name
        base, where = _upstream(service)
        if service.openapi_file is not None:
            try:
                with service.openapi_file.open("rb") as document:
                    content = document.read(SPEC_MAX_BYTES + 1)
            except FileNotFoundError:
                return _refuse(
                    SPEC_FINAL_STATUS,
                    f"spec unavailable for {name}: local document not found: "
                    f"{service.openapi_file}",
                )
            except OSError as error:
                return _refuse(
                    SPEC_FINAL_STATUS,
                    f"spec unavailable for {name}: cannot read local document "
                    f"{service.openapi_file}: {error.strerror}",
                )
            return await asyncio.to_thread(
                _spec_document, name, content, "the local document", httpx.URL(base + "/"), base
            )
        if service.openapi_path is None:
            return _refuse(SPEC_FINAL_STATUS, SPEC_NO_DOCUMENT.format(name=name))
        path = "/" + service.openapi_path.lstrip("/")
        target = httpx.URL(base + path)
        extra = _with_default_header(service, [])
        if isinstance(extra, str):
            return _refuse(DEFAULT_HEADER_STATUS, f"spec unavailable for {name}: {extra}")
        async with httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False,
            timeout=SPEC_FETCH_TIMEOUT, **trust,
        ) as client:
            try:
                for followed in range(SPEC_REDIRECTS_MAX + 1):
                    client.cookies.clear()
                    async with client.stream("GET", target, headers=extra) as upstream:
                        if (
                            300 <= upstream.status_code < 400
                            and upstream.status_code not in SPEC_REDIRECT_RETRIED
                        ):
                            hop = _spec_redirect(name, base, upstream, followed)
                            if isinstance(hop, Response):
                                return hop
                            target = hop
                            continue
                        if not 200 <= upstream.status_code < 300:
                            return _refuse(
                                SPEC_FINAL_STATUS
                                if 400 <= upstream.status_code < 500
                                and upstream.status_code not in SPEC_RETRIED_CLIENT
                                else 502,
                                f"spec unavailable for {name}: "
                                f"upstream answered {upstream.status_code}",
                            )
                        content = await _read_capped(upstream)
                    break
            except httpx.InvalidURL:
                return _refuse(SPEC_FINAL_STATUS, SPEC_REDIRECT_UNREADABLE.format(name=name))
            except httpx.TimeoutException:
                return _refuse(
                    SPEC_FINAL_STATUS,
                    SPEC_TIMED_OUT.format(
                        name=name,
                        address=where,
                        seconds=SPEC_FETCH_TIMEOUT,
                    ),
                )
            except httpx.TransportError as error:
                if _untrusted_certificate(error):
                    return _refuse(
                        CERT_UNTRUSTED_STATUS,
                        "spec unavailable for "
                        + CERT_UNTRUSTED.format(name=name, host=urlsplit(base).hostname),
                    )
                return _refuse(
                    502,
                    f"spec unavailable for {name}: nothing answering on {where}"
                    + ("" if service.address is not None else f"; {spec_remedy}"),
                )
        return await asyncio.to_thread(
            _spec_document, name, content, "the response", target, base
        )

    async def status(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        drop_gone()
        if live is not None:
            states = live()
        elif address_states is not None:
            states = address_states()
        else:
            states = {}
        report = []
        for s in services:
            current = states.get(s.name)
            if current is None:
                report.append(
                    {"name": s.name, "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED}
                )
            else:
                report.append({"name": s.name, "state": current.state, "reason": current.reason})
        return Response(
            content=json.dumps(report),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def recent_calls(request: Request) -> Response:
        """One service's kept calls, newest first, by named field only: no header, no
        default-header value and no response body. The query and the body may hold a credential
        the person typed; the page shows them only for a call the person chooses. exact is False
        when the body text is not the whole body sent: it was cut, or it is not UTF-8."""
        refused = check(request)
        if refused is not None:
            return refused
        resolved = resolve(request)
        if isinstance(resolved, Response):
            return resolved
        answer = []
        for call in reversed(history.calls(resolved.name)):
            body = call.body.decode("utf-8", "replace")
            answer.append(
                {
                    "method": call.method,
                    "path": call.path,
                    "query": call.query,
                    "body": body,
                    "exact": not call.body_cut and body.encode("utf-8") == call.body,
                    "status": call.status,
                    "answered": call.answered,
                }
            )
        return Response(
            content=json.dumps(answer),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def forward_state(name: str) -> str | None:
        """The service's recorded forward state, not-started when none; None without live."""
        if live is None:
            return None
        current = live().get(name)
        return STATUS_NOT_STARTED if current is None else current.state

    def forward_start(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        resolved = resolve(request)
        if isinstance(resolved, Response):
            return resolved
        if resolved.address is not None:
            return _refuse(202, ADDRESS_START_NOOP.format(name=resolved.name))
        state = forward_state(resolved.name)
        if state in CONTROL_RUNNING:
            return _refuse(202, FORWARD_START_NOOP.format(name=resolved.name, state=state))
        page_forward[0](resolved)
        return _refuse(202, f"forward start requested: {resolved.name}")

    def forward_stop(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        resolved = resolve(request)
        if isinstance(resolved, Response):
            return resolved
        if resolved.address is not None:
            return _refuse(200, ADDRESS_STOP_NOOP.format(name=resolved.name))
        state = forward_state(resolved.name)
        if state is not None and state not in CONTROL_RUNNING:
            return _refuse(200, FORWARD_STOP_NOOP.format(name=resolved.name, state=state))
        page_forward[1](resolved)
        return _refuse(200, f"forward stopped: {resolved.name}")

    def forward_start_all(request: Request) -> Response:
        """One start per registered service with no live forward and an allowed context; one
        answer per service, in registry order."""
        refused = check(request)
        if refused is not None:
            return refused
        drop_gone()
        report = []
        for s in services:
            if s.address is not None:
                answer = ADDRESS_START_NOOP.format(name=s.name)
                report.append({"name": s.name, "outcome": START_ALL_SKIPPED, "answer": answer})
                continue
            pattern = denied_pattern(s.context, settings.context_deny)
            if pattern is not None:
                outcome = START_ALL_REFUSED
                answer = (
                    f"refused: context {s.context} of {s.name} matches deny pattern {pattern!r}"
                )
            else:
                state = forward_state(s.name)
                if state in CONTROL_RUNNING:
                    outcome = START_ALL_SKIPPED
                    answer = FORWARD_START_NOOP.format(name=s.name, state=state)
                else:
                    page_forward[0](s)
                    outcome = START_ALL_STARTED
                    answer = f"forward start requested: {s.name}"
            report.append({"name": s.name, "outcome": outcome, "answer": answer})
        return Response(
            content=json.dumps(report),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def entry_request(request: Request) -> tuple[list[dict], object, bool, bool] | Response:
        """The checked entries, proof and batch flag of a services-file request, or the refusal."""
        refused = check(request)
        if refused is not None:
            return refused
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if type(body) is dict and "entries" in body:
            entries = body["entries"]
            if (
                "entry" in body
                or type(entries) is not list
                or not entries
                or any(type(e) is not dict for e in entries)
            ):
                return _refuse(422, f"refused: {writer.REFUSED_INVALID}: {ADD_ENTRIES_INVALID}")
            batch = True
        elif type(body) is not dict or type(body.get("entry")) is not dict:
            return _refuse(
                422,
                f"refused: {writer.REFUSED_INVALID}: body must be a JSON object with an entry object",
            )
        else:
            entries, batch = [body["entry"]], False
        for number, entry in enumerate(entries, 1):
            context = entry.get("context")
            pattern = (
                denied_pattern(context, settings.context_deny) if type(context) is str else None
            )
            if pattern is not None:
                where = f"entry {number}: " if batch else ""
                return _refuse(
                    403, f"refused: {where}context {context} matches deny pattern {pattern!r}"
                )
        return entries, body.get("proof"), batch, body.get(writer.WRITE_CONFIRM) is True

    async def service_preview(request: Request) -> Response:
        received = await entry_request(request)
        if isinstance(received, Response):
            return received
        try:
            if received[2]:
                many = writer.preview_all(services_file, received[0], confirmed=received[3])
                pairs = zip(many.texts, many.entries)
                content = {
                    "entries": [{"entry": t, "values": v} for t, v in pairs],
                    "proof": many.proof,
                }
            else:
                shown = writer.preview(services_file, received[0][0], confirmed=received[3])
                content = {"entry": shown.text, "proof": shown.proof}
        except writer.AddRefused as error:
            return _refuse(ADD_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}")
        return Response(
            content=json.dumps(content),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def join_added(added_all: tuple[Service, ...]) -> list[str]:
        """Joins each added service to the app unless its name or local port is held; the skipped names."""
        nonlocal services, by_name, page
        skipped = []
        with joining:
            for added in added_all:
                taken = {s.local_port for s in services if s.local_port is not None}
                if added.name in by_name or (
                    added.local_port is not None and added.local_port in taken
                ):
                    skipped.append(added.name)
                    continue
                by_name = {**by_name, added.name: added}
                services = (*services, added)
            if len(skipped) < len(added_all):
                page = _page(
                    token, services, own_host, listing=listing, add=page_add, probe=listed_on,
                    end_leftovers=settings.up_end_leftovers, namespaces=namespaces_on,
                    local_ports=listening_on, contexts=contexts_on,
                )
        return skipped

    async def service_add(request: Request) -> Response:
        nonlocal services, by_name, page
        received = await entry_request(request)
        if isinstance(received, Response):
            return received
        if received[2]:
            try:
                many = writer.add_all(
                    services_file, received[0], received[1], confirmed=received[3]
                )
            except writer.AddRefused as error:
                return _refuse(
                    ADD_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}"
                )
            added_all = parse_registry("".join(many.texts).encode("utf-8"), services_file)
            skipped = join_added(added_all)
            await check_each(tuple(s for s in added_all if s.name not in skipped))
            names = ", ".join(s.name for s in added_all)
            if skipped:
                return _refuse(
                    200, f"{ADD_DONE_MANY}{names}; {JOIN_SKIPPED}: {', '.join(skipped)}"
                )
            return _refuse(200, ADD_DONE_MANY + names)
        try:
            shown = writer.add(
                services_file, received[0][0], received[1], confirmed=received[3]
            )
        except writer.AddRefused as error:
            return _refuse(ADD_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}")
        (added,) = parse_registry(shown.text.encode("utf-8"), services_file)
        with joining:
            if added.name in by_name or (
                added.local_port is not None
                and added.local_port in {s.local_port for s in services}
            ):
                return _refuse(200, f"{ADD_DONE}{added.name}; {JOIN_SKIPPED}")
            by_name = {**by_name, added.name: added}
            services = (*services, added)
            page = _page(
                token, services, own_host, listing=listing, add=page_add, probe=listed_on,
                end_leftovers=settings.up_end_leftovers, namespaces=namespaces_on,
                local_ports=listening_on, contexts=contexts_on,
            )
        await check_each((added,))
        return _refuse(200, ADD_DONE + added.name)

    def service_settings(request: Request) -> Response:
        """One registered service's kind and editable settings from the held registry; no kubectl,
        no upstream request and no deny-list check, since nothing is started or reached."""
        refused = check(request)
        if refused is not None:
            return refused
        drop_gone()
        name = request.path_params["service"]
        if name not in by_name:
            return _refuse(404, f"unknown service: {name}")
        service = by_name[name]
        if service.address is not None:
            answer = {"kind": SETTINGS_KIND_ADDRESS, "address": service.address}
        else:
            answer = {
                "kind": SETTINGS_KIND_KUBERNETES,
                "remotePort": service.remote_port,
                "localPort": service.local_port,
            }
        answer |= {
            "readOnly": service.read_only,
            "openapiPath": service.openapi_path,
            "openapiFile": None if service.openapi_file is None else str(service.openapi_file),
            "environment": service.environment,
        }
        return Response(
            content=json.dumps(answer),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def edit_request(
        request: Request,
    ) -> tuple[services_rewrite.Change, object, bool] | Response:
        """The checked change, proof and write confirmation of an edit request, or the refusal;
        no deny-list check, since an edit starts and reaches nothing."""
        refused = check(request)
        if refused is not None:
            return refused
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if (
            type(body) is not dict
            or type(body.get("name")) is not str
            or type(body.get("values")) is not dict
            or any(type(v) not in (str, int, bool) for v in body["values"].values())
        ):
            return _refuse(422, f"refused: {services_rewrite.REFUSED_INVALID}: {EDIT_BODY_INVALID}")
        change = services_rewrite.Change(body["name"], dict(body["values"]))
        return change, body.get("proof"), body.get(writer.WRITE_CONFIRM) is True

    def take_edited(name: str, now: str) -> Service | None:
        """Replaces the held entry named name with the services file's entry named now, which
        differs from name only after a rename; a rename also forgets the old name's calls. The
        caller holds joining. An unreadable or invalid file, or a name not held or not in the
        file, changes nothing. Returns the held entry when its forward must end, else None."""
        nonlocal services, by_name, page
        old = by_name.get(name)
        if old is None:
            return None
        try:
            data = services_rewrite.read_services(services_file)
            fresh = {s.name: s for s in parse_registry(data, services_file)}.get(now)
        except (services_rewrite.RewriteRefused, RegistryError):
            return None
        if fresh is None:
            return None
        services = tuple(fresh if s.name == name else s for s in services)
        by_name = {s.name: s for s in services}
        if now != name:
            history.drop(name)
        page = _page(
            token, services, own_host, listing=listing, add=page_add, probe=listed_on,
            gated=gated, refusing=refusing, end_leftovers=settings.up_end_leftovers,
            namespaces=namespaces_on, local_ports=listening_on, contexts=contexts_on,
        )
        moved = old.address is None and (old.name, old.remote_port, old.local_port) != (
            fresh.name, fresh.remote_port, fresh.local_port
        )
        if end_forward is None or not moved or forward_state(name) not in CONTROL_RUNNING:
            return None
        return old

    def edit_refusal(error: services_rewrite.RewriteRefused) -> Response:
        """The one-line answer to a refused edit, its status looked up by its reason."""
        return _refuse(EDIT_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}")

    async def service_edit_preview(request: Request) -> Response:
        """One named entry's previewed change and its proof; reads the file and writes nothing."""
        received = await edit_request(request)
        if isinstance(received, Response):
            return received
        change, _, confirmed = received
        try:
            shown = services_rewrite.preview(
                services_rewrite.read_services(services_file),
                services_file,
                change,
                confirmed=confirmed,
            )
        except services_rewrite.RewriteRefused as error:
            return edit_refusal(error)
        return Response(
            content=json.dumps({"entry": shown.text, "proof": shown.proof}),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def service_edit_apply(request: Request) -> Response:
        """One named entry's guarded rewrite, saving a copy first, when the proof matches. The
        write and the held swap share one hold of the lock, so no request between them reads a
        renamed service as removed; it answers the name the service has now."""
        received = await edit_request(request)
        if isinstance(received, Response):
            return received
        change, proof, confirmed = received
        now = change.values.get("name", change.name)
        drop_gone()
        try:
            with joining:
                copy = services_rewrite.apply(services_file, change, proof, confirmed=confirmed)
                ended = take_edited(change.name, now)
        except services_rewrite.RewriteRefused as error:
            return edit_refusal(error)
        if ended is not None:
            end_forward(ended)
        if now != change.name:
            await check_each(tuple(s for s in services if s.name == now))
        return Response(
            content=json.dumps({"name": now, "saved": copy.name}),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def remove_request(request: Request) -> tuple[services_rewrite.Cut, object] | Response:
        """The checked cut and proof of a remove request, or the refusal; no deny-list check,
        since a removal starts and reaches nothing."""
        refused = check(request)
        if refused is not None:
            return refused
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if type(body) is not dict or type(body.get("name")) is not str:
            return _refuse(
                422, f"refused: {services_rewrite.REFUSED_INVALID}: {REMOVE_BODY_INVALID}"
            )
        return services_rewrite.Cut(body["name"]), body.get("proof")

    def take_removed(name: str) -> Service | None:
        """Drops the held entry named name under the lock and rebuilds the page; a name not held
        changes nothing. Returns the dropped entry when its forward must end, else None."""
        nonlocal services, by_name, page
        with joining:
            old = by_name.get(name)
            if old is None:
                return None
            services = tuple(s for s in services if s.name != name)
            by_name = {s.name: s for s in services}
            history.drop(name)
            page = _page(
                token, services, own_host, listing=listing, add=page_add, probe=listed_on,
                gated=gated, refusing=refusing, end_leftovers=settings.up_end_leftovers,
                namespaces=namespaces_on, local_ports=listening_on, contexts=contexts_on,
            )
        if end_forward is None or old.address is not None:
            return None
        if forward_state(name) not in CONTROL_RUNNING:
            return None
        return old

    async def service_remove_preview(request: Request) -> Response:
        """One named entry's exact outgoing text and its proof; reads the file, writes nothing."""
        received = await remove_request(request)
        if isinstance(received, Response):
            return received
        cut, _ = received
        try:
            shown = services_rewrite.preview(
                services_rewrite.read_services(services_file), services_file, cut
            )
        except services_rewrite.RewriteRefused as error:
            return edit_refusal(error)
        return Response(
            content=json.dumps({"entry": shown.text, "proof": shown.proof}),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def service_remove_apply(request: Request) -> Response:
        """Cuts one named entry through the guarded rewrite, saving a copy first, when the proof
        matches; the service leaves the app at once and a live forward ends once."""
        received = await remove_request(request)
        if isinstance(received, Response):
            return received
        cut, proof = received
        try:
            copy = services_rewrite.apply(services_file, cut, proof)
        except services_rewrite.RewriteRefused as error:
            return edit_refusal(error)
        ended = take_removed(cut.name)
        if ended is not None:
            end_forward(ended)
        return Response(
            content=json.dumps({"name": cut.name, "saved": copy.name}),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def allowed_context(request: Request) -> str | Response:
        """The allowed, undenied context a discovery request names, or the refusal; no kubectl."""
        refused = check(request)
        if refused is not None:
            return refused
        context = request.query_params.get("context", "")
        if context not in allow_list():
            return _refuse(403, DISCOVERY_NOT_ALLOWED)
        if denied_pattern(context, settings.context_deny) is not None:
            return _refuse(403, DISCOVERY_DENIED)
        return context

    def listing_target(request: Request) -> tuple[str, str] | Response:
        """The allowed context and well-formed namespace a listing request names, or the refusal."""
        context = allowed_context(request)
        if isinstance(context, Response):
            return context
        namespace = request.query_params.get("namespace", "")
        if not namespace.strip():
            return _refuse(422, DISCOVERY_NAMESPACE_NEEDED)
        if not dns_label(namespace):
            return _refuse(422, DISCOVERY_BAD_NAMESPACE)
        return context, namespace

    def file_digest() -> str | None:
        """The SHA-256 hex digest of the services file's bytes now, or None when it cannot be read."""
        try:
            return hashlib.sha256(services_file.read_bytes()).hexdigest()
        except OSError:
            return None

    shared_listing = SharedReads()

    def read_listing(
        context: str, namespace: str
    ) -> tuple[tuple[str, ...] | str, tuple[str, ...] | None]:
        """One listing's kubectl reads: the names, then, with read_readiness given and the names
        read, their readiness; concurrent listings of one context and namespace share them."""
        listed = list_services(context, namespace)
        if isinstance(listed, str) or read_readiness is None:
            return listed, None
        return listed, read_readiness(context, namespace, listed)

    def discovery(request: Request) -> Response:
        target = listing_target(request)
        if isinstance(target, Response):
            return target
        context, namespace = target
        digest = file_digest() if page_add else None
        listed, reads = shared_listing.run(
            (context, namespace), lambda: read_listing(context, namespace)
        )
        if listed == LISTING_NO_NAMESPACE:
            return _refuse(404, DISCOVERY_NO_NAMESPACE.format(namespace=namespace))
        if isinstance(listed, str):
            return _refuse(502, listed)
        body: list = list(listed)
        if read_readiness is not None:
            body = []
            registered = _registered_names(services, context, namespace)
            for name, read in zip(listed, reads, strict=True):
                state = read in READINESS_STATES
                body.append(
                    {"name": name, "readiness": read if state else None,
                     "reason": None if state else read, "registered": name in registered}
                )
        return Response(
            content=json.dumps(body),
            media_type="application/json",
            headers={"Cache-Control": "no-store"}
            | ({} if digest is None else {SERVICES_READ_HEADER: digest}),
        )

    def namespaces(request: Request) -> Response:
        context = allowed_context(request)
        if isinstance(context, Response):
            return context
        listed = list_namespaces(context)
        if listed == NAMESPACES_FORBIDDEN:
            return _refuse(403, NAMESPACES_REFUSED)
        if isinstance(listed, str):
            return _refuse(502, listed)
        return Response(
            content=json.dumps(list(listed)),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def context_mark(name: str, allowed: tuple[str, ...]) -> str:
        """The one mark of a context name; the deny-list wins, as it does in allowed_context."""
        if denied_pattern(name, settings.context_deny) is not None:
            return CONTEXT_REFUSED
        return CONTEXT_ALLOWED if name in allowed else CONTEXT_NEITHER

    def contexts(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        listed = list_contexts()
        if isinstance(listed, str):
            return _refuse(502, listed)
        allowed = allow_list()
        marked = [{"name": name, "mark": context_mark(name, allowed)} for name in listed]
        return Response(
            content=json.dumps(marked),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def unaddable(name: str) -> Response | None:
        """The refusal of a context name that may not go on the allow list, or None; both deny
        lists, the one in force and the one the settings hold now, come before any kubectl call."""
        if denied_pattern(name, settings.context_deny) is not None:
            return _refuse(403, DISCOVERY_DENIED)
        try:
            deny_now = resolve_settings(os.environ).context_deny
        except SettingsError as error:
            return _refuse(422, f"refused: {services_rewrite.REFUSED_INVALID}: {error}")
        if denied_pattern(name, deny_now) is not None:
            return _refuse(403, DISCOVERY_DENIED)
        listed = list_contexts()
        if isinstance(listed, str):
            return _refuse(502, listed)
        if name not in listed:
            return _refuse(404, CONTEXT_UNKNOWN)
        return None

    def added_context(name: str, proof: object, writing: bool) -> Response:
        """The previewed or, when writing, applied addition of one context to the allow list."""
        refused = unaddable(name)
        if refused is not None:
            return refused
        copy = None
        try:
            if writing:
                change, copy = settings_rewrite.apply_context(name, proof)
            else:
                change = settings_rewrite.plan_context(name)
        except SettingsError as error:
            return _refuse(422, f"refused: {services_rewrite.REFUSED_INVALID}: {error}")
        except services_rewrite.RewriteRefused as error:
            return edit_refusal(error)
        overridden = os.environ.get(change.key, "").strip()
        answer = {
            "context": name,
            "old": change.old_line,
            "new": change.new_line,
            "note": settings_rewrite.SET_OVERRIDDEN.format(key=change.key) if overridden else None,
        }
        changes = change.after != change.before
        if writing:
            answer |= {"written": changes, "saved": None if copy is None else copy.name}
        else:
            answer |= {"proof": change.proof, "changes": changes}
        return Response(
            content=json.dumps(answer),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def context_addition(request: Request, writing: bool) -> Response:
        """Checks and reads a preview or apply request, then answers it off the event loop."""
        refused = check(request)
        if refused is not None:
            return refused
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if type(body) is not dict or type(body.get("context")) is not str:
            return _refuse(422, CONTEXT_BODY_INVALID)
        return await asyncio.to_thread(added_context, body["context"], body.get("proof"), writing)

    async def context_preview(request: Request) -> Response:
        """One context's previewed addition to the allow list and its proof; writes nothing."""
        return await context_addition(request, False)

    async def context_apply(request: Request) -> Response:
        """Adds one context to the settings file's allow list, only with the preview's proof."""
        return await context_addition(request, True)

    async def probe(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        resolved = resolve(request)
        if isinstance(resolved, Response):
            result = {"state": PROBE_REFUSED}
        else:
            trust = await _service_trust(resolved)
            if isinstance(trust, Response):
                return trust
            base = _upstream(resolved)[0] if resolved.address is not None else None
            result = await _probe(
                resolved.name, resolved.local_port, transport, base, trust=trust
            )
        return Response(
            content=json.dumps(result),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def typed_address_check(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        typed = body.get("addresses") if type(body) is dict else None
        if (
            type(typed) is not list
            or not 1 <= len(typed) <= ADDRESS_CHECK_LIMIT
            or any(type(t) is not str for t in typed)
        ):
            return _refuse(422, ADDRESS_CHECK_INVALID)
        drop_gone()
        results = await check_addresses(typed, services, settings.port, transport)
        return Response(
            content=json.dumps({"results": results}),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def local_listening(request: Request) -> Response:
        """The loopback TCP listeners from one listening() call; no connection, no process id."""
        refused = check(request)
        if refused is not None:
            return refused
        drop_gone()
        found = listening(settings.port, services)
        if isinstance(found, str):
            return _refuse(LISTENING_FAILED_STATUS, found)
        return Response(
            content=json.dumps([{"port": p, "process": c} for p, c in found]),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    def probe_listed(context: str, namespace: str, name: str) -> dict:
        """One listed service's probe result over a short-lived forward; the one listed probe path."""
        with listed_forward(context, namespace, name) as opened:
            if isinstance(opened, str):
                result = {"state": PROBE_FORWARD_FAILED, "reason": opened}
            else:
                result = asyncio.run(_probe(name, opened.local_port, transport))
                if result["state"] in (PROBE_FOUND, PROBE_NO_DOCUMENT, PROBE_WEB_PAGE):
                    result["port"] = opened.port
        return result

    def listed_probe(request: Request) -> Response:
        target = listing_target(request)
        if isinstance(target, Response):
            return target
        context, namespace = target
        name = request.query_params.get("service", "")
        if not dns_label(name):
            return _refuse(422, LISTED_BAD_SERVICE)
        result = probe_listed(context, namespace, name)
        return Response(
            content=json.dumps(result),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def one_press(request: Request) -> Response:
        refused = check(request)
        if refused is not None:
            return refused
        if not probe_on:
            return _refuse(403, ONE_PRESS_PROBING_OFF)
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        selected = body.get("selected") if type(body) is dict else None
        keys = ("context", "namespace", "service")
        if (
            type(selected) is not list
            or not selected
            or any(
                type(item) is not dict
                or any(type(item.get(k)) is not str for k in keys)
                or type(item.get("readOnly", True)) is not bool
                for item in selected
            )
        ):
            return _refuse(422, ONE_PRESS_INVALID)
        items = [(item["context"], item["namespace"], item["service"]) for item in selected]
        allowed = allow_list()
        for context, namespace, service in items:
            if context not in allowed:
                return _refuse(403, DISCOVERY_NOT_ALLOWED)
            if denied_pattern(context, settings.context_deny) is not None:
                return _refuse(403, DISCOVERY_DENIED)
            if not dns_label(namespace):
                return _refuse(422, DISCOVERY_BAD_NAMESPACE)
            if not dns_label(service):
                return _refuse(422, LISTED_BAD_SERVICE)
        if len(set(items)) != len(items):
            return _refuse(422, ONE_PRESS_TWICE)
        environment = None
        read = None
        confirmed = None
        if page_add:
            environment = body.get("environment")
            if not (type(environment) is str and environment.strip()):
                return _refuse(
                    422, f"refused: {writer.REFUSED_INVALID}: {ADD_MISSING_ONE}environment"
                )
            read = body.get("read")
            confirmed = body.get(writer.WRITE_CONFIRM)
            try:
                writer.check_access(selected, confirmed)
            except writer.AddRefused as error:
                return _refuse(
                    ADD_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}"
                )
        read_write = {
            (item["context"], item["namespace"], item["service"])
            for item in selected
            if item.get("readOnly") is False
        }
        return await asyncio.to_thread(press, items, environment, read, read_write, confirmed)

    def press(
        items: list[tuple[str, str, str]],
        environment: str | None,
        read: object,
        read_write: set[tuple[str, str, str]],
        confirmed: object,
    ) -> Response:
        """Probes every selected listed service PROBE_ALL_LIMIT at a time and, with adding on,
        appends every addable one in one write, only when the file is unchanged since the listing."""
        changed = _refuse(409, f"refused: {writer.REFUSED_CHANGED}: {ONE_PRESS_CHANGED}")
        if page_add:
            try:
                data = services_file.read_bytes()
            except OSError:
                return _refuse(
                    422,
                    f"refused: {writer.REFUSED_INVALID}: cannot read services file {services_file}",
                )
            if hashlib.sha256(data).hexdigest() != read:
                return changed
            try:
                taken = {s.name for s in parse_registry(data, services_file)} | set(by_name)
            except RegistryError as error:
                return _refuse(422, f"refused: {writer.REFUSED_INVALID}: {error}")
        else:
            taken = set(by_name)
        with ThreadPoolExecutor(max_workers=PROBE_ALL_LIMIT) as pool:
            probed = list(pool.map(lambda item: probe_listed(*item), items))
        addable = [i for i, r in enumerate(probed) if r["state"] in ONE_PRESS_ADDABLE]
        addable_names = [items[i][2] for i in addable]
        shared = {n for n in addable_names if addable_names.count(n) > 1}
        results: list[dict] = []
        renames: list[dict] = []
        entries: list[dict] = []
        for (context, namespace, service), r in zip(items, probed, strict=True):
            result = {
                "context": context, "namespace": namespace, "service": service,
                "state": r["state"],
            }
            results.append(result)
            if r["state"] not in ONE_PRESS_ADDABLE:
                reason = PROBE_PHRASES[r["state"]] + (f": {r['reason']}" if "reason" in r else "")
                result |= {"outcome": ONE_PRESS_NOT_ADDED, "name": None, "reason": reason}
                continue
            forms = (service, f"{service}-{namespace}", f"{service}-{namespace}-{context}")
            start = 1 if service in shared else 0
            chosen = next((form for form in forms[start:] if form not in taken), None)
            if chosen is None:
                reason = ONE_PRESS_NAME_TAKEN.format(
                    name=service, namespace=namespace, context=context
                )
                result |= {"outcome": ONE_PRESS_NOT_ADDED, "name": None, "reason": reason}
                continue
            taken.add(chosen)
            result |= {"outcome": ONE_PRESS_ADDABLE[r["state"]], "name": chosen, "reason": None}
            if chosen != service:
                renames.append({"from": service, "to": chosen})
            entry = {
                "name": chosen, "context": context, "namespace": namespace,
                "target": FILL_TARGET_PREFIX + service, "remotePort": r["port"],
                "environment": environment,
            }
            if r["state"] == PROBE_FOUND:
                entry["openapiPath"] = r["path"]
            if (context, namespace, service) in read_write:
                entry["readOnly"] = False
            entries.append(entry)
        written = False
        next_start: list[str] = []
        if page_add and entries:
            try:
                many = writer.preview_all(services_file, entries, confirmed=confirmed)
                if many.proof.partition(":")[0] != read:
                    return changed
                shown = writer.add_all(
                    services_file, list(many.entries), many.proof, confirmed=confirmed
                )
            except writer.AddRefused as error:
                return _refuse(
                    ADD_REFUSED_STATUS[error.reason], f"refused: {error.reason}: {error}"
                )
            next_start = join_added(
                parse_registry("".join(shown.texts).encode("utf-8"), services_file)
            )
            written = True
        content = {
            "results": results,
            "renames": renames,
            "written": written,
            "needs": None if page_add else ONE_PRESS_ADD_SETTING,
            "next_start": next_start,
        }
        return Response(
            content=json.dumps(content),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    proxy_route = Route("/proxy/{service}/{path:path}", relay, methods=PROXY_METHODS)
    routes = [
        Route("/", root, methods=["GET"]),
        Route("/spec/{service}", spec, methods=["GET"]),
        Route("/status", status, methods=["GET"]),
        Route("/calls/{service}", recent_calls, methods=["GET"]),
        Route(VIEWER_ROUTE, viewer, methods=["GET"]),
        proxy_route,
    ]
    if page_controls:
        at = routes.index(proxy_route)
        routes[at:at] = [
            Route("/forward/{service}/start", forward_start, methods=["POST"]),
            Route("/forward/{service}/stop", forward_stop, methods=["POST"]),
            Route(START_ALL_PATH, forward_start_all, methods=["POST"]),
        ]
    if page_add:
        at = routes.index(proxy_route)
        routes[at:at] = [
            Route("/services/preview", service_preview, methods=["POST"]),
            Route("/services/add", service_add, methods=["POST"]),
            Route(SETTINGS_ROUTE, service_settings, methods=["GET"]),
            Route(EDIT_PREVIEW_PATH, service_edit_preview, methods=["POST"]),
            Route(EDIT_APPLY_PATH, service_edit_apply, methods=["POST"]),
            Route(REMOVE_PREVIEW_PATH, service_remove_preview, methods=["POST"]),
            Route(REMOVE_APPLY_PATH, service_remove_apply, methods=["POST"]),
        ]
    if discovery_on:
        routes.insert(routes.index(proxy_route), Route(DISCOVERY_PATH, discovery, methods=["GET"]))
    if list_contexts is not None:
        routes.insert(routes.index(proxy_route), Route(CONTEXTS_PATH, contexts, methods=["GET"]))
    if list_contexts is not None and read_allow_list is not None:
        at = routes.index(proxy_route)
        routes[at:at] = [
            Route(CONTEXT_PREVIEW_PATH, context_preview, methods=["POST"]),
            Route(CONTEXT_APPLY_PATH, context_apply, methods=["POST"]),
        ]
    if namespaces_on:
        routes.insert(routes.index(proxy_route), Route(NAMESPACES_PATH, namespaces, methods=["GET"]))
    if probe_on:
        routes.insert(routes.index(proxy_route), Route(PROBE_ROUTE, probe, methods=["POST"]))
        routes.insert(
            routes.index(proxy_route), Route(ADDRESS_CHECK_PATH, typed_address_check, methods=["POST"])
        )
    if listening_on:
        routes.insert(
            routes.index(proxy_route), Route(LISTENING_PATH, local_listening, methods=["GET"])
        )
    if listed_on:
        routes.insert(
            routes.index(proxy_route), Route(LISTED_PROBE_PATH, listed_probe, methods=["POST"])
        )
    if discovery_on and listed_forward is not None:
        routes.insert(routes.index(proxy_route), Route(ONE_PRESS_PATH, one_press, methods=["POST"]))
    middleware = [Middleware(RequestLog, emit=request_log)] if request_log is not None else []
    refusals = {404: UNKNOWN_ROUTE_REFUSAL, 405: METHOD_REFUSAL}

    async def refuse_unserved(request: Request, exc: HTTPException) -> Response:
        """portdeck's own line for a path it does not serve (404) or a method a path does not
        accept (405); the status and any Allow header stay as the router set them."""
        return PlainTextResponse(
            refusals[exc.status_code], status_code=exc.status_code, headers=exc.headers
        )

    handlers = {status: refuse_unserved for status in refusals}
    app = Starlette(routes=routes, middleware=middleware, exception_handlers=handlers)
    app.state.call_history = history
    return app
