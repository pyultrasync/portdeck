"""The dashboard page: its markup, scripts and the code that assembles them. Its styles are in
page_styles.py and the labels its parts share in page_labels.py.

`_page` returns the whole page as text and proxy.py serves it. Names both modules use are defined
here, because proxy.py imports this module and never the reverse.
"""

import html
import json
from collections.abc import Mapping
from urllib.parse import quote, urlsplit

from portdeck.page_labels import (
    ADD_DONE,
    ADD_DONE_MANY,
    ADD_ENABLE_NOTE,
    ADD_MISSING_MANY,
    ADD_MISSING_ONE,
    ADDRESS_FIELD_LABELS,
    ANSWER_LIVE,
    BANNER_CLASS,
    BATCH_SELECT_ONE,
    BATCH_SUMMARY_ID,
    CATALOG_BLANK,
    CATALOG_EMPTY_ID,
    DISCOVERY_EMPTY_ID,
    DISCOVERY_HEADING_ID,
    DISCOVERY_INTRO_ID,
    EDIT_SAVED_AS,
    EMPTY_CARD_ID,
    FIELD_LABELS,
    FORWARD_HOOK_OFF,
    FORWARD_HOOK_ON,
    FREE_LABEL,
    HISTORY_LABEL,
    JOIN_SKIPPED,
    LISTING_REGISTERED,
    LOAD_UNREACHABLE,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    PROBE_BUSY,
    RAIL_BODY_ID,
    RAIL_TOGGLE_ID,
    REQUIRED_MARK,
    SERVICES_HEAD_ID,
    SUMMARY_ID,
    TAB_COUNT_CLASS,
    TAB_DISCOVERY_LABEL,
    TAB_SERVICES_LABEL,
    TOOLBAR_ID,
    VIEWER_EMPTY_ID,
    VIEWER_HEADING_ID,
)
from portdeck.page_styles import (  # noqa: F401
    ADD_BOX_STYLE,
    ANSWER_SELECTOR,
    CARD_TABLE_STYLE,
    CONTROL_STYLE,
    DISABLED_STYLE,
    EMPTY_CARD_STYLE,
    FONT_STACK,
    FORWARD_DOT_STYLE,
    NARROW_OPEN,
    NOTICE_STYLE,
    PAGE_FONT,
    PAGE_SPACING,
    PAGE_STYLE,
    PAGE_TEXT,
    PANEL_LINES_STYLE,
    RAIL_CLOSED,
    RAIL_NARROW,
    RAIL_STYLE,
    RAIL_WIDE,
    RESULT_TONES,
    SERVICES_HEAD_STYLE,
    SHELL_CLOSED,
    TOOLBAR_STYLE,
    WIDE_OPEN,
)
from portdeck.registry import (
    ADDRESS_SCHEMES,
    FIELDS,
    REQUEST_DROP,
    REQUEST_DROP_PREFIXES,
    REQUEST_HEADER,
    TOKEN_HEADER,
    Service,
)

LOOPBACK_HOST = "127.0.0.1"
UNFILLED_HEADER = frozenset({"", "bearer"})
READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
PROXY_METHODS = ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]
READ_ONLY_MARK = (
    "read-only: " + ", ".join(m for m in PROXY_METHODS if m in READ_ONLY_METHODS) + " only"
)
REFUSED_HEADER = "x-portdeck-refused"
BASE_PATH_HEADER = "x-portdeck-base-path"
SCALAR_INTEGRITY = "sha384-+7ESN8b9Ljg46TCYKedZUlhF/wfZbOt78aV/DtoU3anEElh8Q2eXsyhQ9W5lAZD4"
VIEWER_ROUTE = "/viewer/standalone.js"
EMPTY_MESSAGE = (
    "No services are registered. Add them to the services file described in docs/SETUP.md."
)
CATALOG_NO_MATCH_OPEN = 'No services match "'
CATALOG_NO_MATCH_CLOSE = '".'
CATALOG_EMPTY_ELEMENT = f'<p id="{CATALOG_EMPTY_ID}"></p>\n'
VIEWER_EMPTY = "No API document is loaded yet. Start a forward and its document loads here."
VIEWER_EMPTY_ELEMENT = f'<div id="{VIEWER_EMPTY_ID}">{VIEWER_EMPTY}</div>\n'
VIEWER_HEADING = f'<h2 id="{VIEWER_HEADING_ID}">API viewer</h2>\n'
EMPTY_CARD_BUTTON_ID = "portdeck-empty-card-go"
EMPTY_CARD_TITLE = "No services yet."
EMPTY_CARD_LINE = "Find services in a cluster, or add one by hand."
EMPTY_CARD_BUTTON = "Find or add services in Discovery"
EMPTY_CARD_OPEN = f'<div id="{EMPTY_CARD_ID}" hidden>\n'
EMPTY_CARD_ELEMENT = EMPTY_CARD_OPEN + f"<p>{EMPTY_MESSAGE}</p>\n</div>\n"
EMPTY_CARD_FIND_ELEMENT = (
    EMPTY_CARD_OPEN
    + f"<p><strong>{EMPTY_CARD_TITLE}</strong></p>\n<p>{EMPTY_CARD_LINE}</p>\n"
    + f'<button type="button" id="{EMPTY_CARD_BUTTON_ID}">{EMPTY_CARD_BUTTON}</button>\n'
    + "</div>\n"
)
NO_DOCUMENT_MARK = "no API document"
STATUS_NOT_STARTED = "not-started"
REASON_NOT_STARTED = "forward not started"
LOAD_EVERY_MS = 1000
LOAD_ATTEMPTS = 20
LOAD_GAVE_UP = "; stopped retrying"
ANSWER_LIVE_MARKUP = "".join(f' {name}="{value}"' for name, value in ANSWER_LIVE)
ANSWER_LIVE_SCRIPT = "".join(
    f"  answer.setAttribute({json.dumps(name)}, {json.dumps(value)});\n"
    for name, value in ANSWER_LIVE
)
GATE_UNREAD = "forward state not read"
STATUS_READ_LIMIT_MS = 2000
REFUSED_ROW_LINE = "not loaded: forward is "
REFUSED_ROW_START = "; press start"
CATALOG_EVERY_MS = 2000
CATALOG_LOADING = "loading"
CATALOG_LOADED = "loaded"
CATALOG_NOT_LOADED = "not loaded: "
CATALOG_RUNNING = "running"
CATALOG_LOAD_AGAIN = "load again"
CATALOG_VIEW = "view"
OPERATION_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
CONTROL_RUNNING = ("starting", "running", "retrying")
CONTROL_NEXT = {"start": "stop", "stop": "start"}
CONTROL_ENDED = "forward start ended: "
CONTROL_SETTLED = {"start": CATALOG_RUNNING, "stop": "stopped"}
FORWARD_MARK_ON = "forwarding"
FORWARD_MARK_OFF = "not forwarding"
START_ALL_LABEL = "start all idle"
START_ALL_HOOK = "portdeck-start-all"
START_ALL_PATH = "/forward/start-all"
START_ALL_REFUSED = "refused"
START_ALL_AT = "</div>\n<table"
START_ALL_ELEMENT = f'<button type="button" id="{START_ALL_HOOK}">{START_ALL_LABEL}</button>\n'
CATALOG_COLUMNS = ("namespace", "service", "environment", "forward", "document", "action")
CATALOG_LABELS = {
    "namespace": "namespace",
    "service": "service",
    "environment": "environment",
    "forward": "forward",
    "document": "API document",
    "action": "action",
}
CATALOG_HEAD = f'<th scope="col">{CATALOG_LABELS["document"]}</th></tr></thead>'
CONTROL_HEAD = (
    f'<th scope="col">{CATALOG_LABELS["document"]}</th>'
    f'<th scope="col">{CATALOG_LABELS["action"]}</th></tr></thead>'
)
EDIT_PREVIEW_PATH = "/services/edit/preview"
EDIT_APPLY_PATH = "/services/edit/apply"
REMOVE_PREVIEW_PATH = "/services/remove/preview"
REMOVE_APPLY_PATH = "/services/remove/apply"
SETTINGS_ROUTE = "/services/{service}/settings"
SETTINGS_KIND_KUBERNETES = "kubernetes"
SETTINGS_KIND_ADDRESS = "address"
ONE_PRESS_PATH = "/discovery/add"
SERVICES_READ_HEADER = "x-portdeck-services-read"
ONE_PRESS_NOT_ADDED = "not-added"
ONE_PRESS_ADDABLE = {"found": "found", "no-document": "no-document", "web-page": "no-document"}
ONE_PRESS_PROBE_SETTING = "PORTDECK_PAGE_DISCOVERY"
DISCOVERY_PATH = "/discovery/services"
NAMESPACES_PATH = "/discovery/namespaces"
NAMESPACES_LIST_ID = "portdeck-listing-namespaces"
CONTEXTS_PATH = "/discovery/contexts"
CONTEXT_ALLOWED = "allowed"
CONTEXT_REFUSED = "refused"
CONTEXT_NEITHER = "neither"
CONTEXT_PREVIEW_PATH = "/discovery/contexts/preview"
CONTEXT_APPLY_PATH = "/discovery/contexts/apply"
CONTEXTS_ID = "portdeck-contexts"
CONTEXTS_HEADING = "cluster contexts on this machine"
CONTEXTS_NONE = "kubectl knows no contexts on this machine"
CONTEXT_MARKS = {
    CONTEXT_ALLOWED: "allowed",
    CONTEXT_REFUSED: "refused by the deny list",
    CONTEXT_NEITHER: "not on the allow list",
}
CONTEXT_ADD_LABEL = "add"
CONTEXT_CONFIRM_LABEL = "confirm add "
CONTEXT_ADDED = "added to the settings file: "
CONTEXT_UNCHANGED = "already in the settings file, nothing changed: "
PROBE_FOUND = "found"
PROBE_NO_DOCUMENT = "no-document"
PROBE_WEB_PAGE = "web-page"
PROBE_NOT_HTTP = "not-http"
PROBE_TIMED_OUT = "timed-out"
PROBE_REFUSED = "refused"
PROBE_STATES = (
    PROBE_FOUND,
    PROBE_NO_DOCUMENT,
    PROBE_WEB_PAGE,
    PROBE_NOT_HTTP,
    PROBE_TIMED_OUT,
    PROBE_REFUSED,
)
PROBE_FORWARD_FAILED = "forward-failed"
FORWARD_PHRASES = {
    STATUS_NOT_STARTED: "Forwarding has not started",
    "starting": "Forwarding is starting",
    "running": "Forwarding is running",
    "retrying": "Forwarding is retrying",
    "needs-login": "Cluster login needed",
    "denied": "Context is on the deny-list",
    "failed": "Forwarding failed",
    "stopped": "Forwarding is stopped",
    "not-answering": "Address is not answering",
}
ADDRESS_ANSWERING = "Address is answering"
ADDRESS_NOT_ANSWERING = FORWARD_PHRASES["not-answering"]
ADDRESS_PHRASES = {CATALOG_RUNNING: ADDRESS_ANSWERING, "not-answering": ADDRESS_NOT_ANSWERING}
PROBE_PHRASES = {
    PROBE_FOUND: "Document found at",
    PROBE_NO_DOCUMENT: "No API document found",
    PROBE_WEB_PAGE: "Answers with a web page, not an API document",
    PROBE_NOT_HTTP: "Does not answer HTTP",
    PROBE_TIMED_OUT: "No answer in time",
    PROBE_REFUSED: "Connection refused",
    PROBE_FORWARD_FAILED: "Forward could not start",
}
ADDRESS_CHECK_PATH = "/discovery/addresses"
LISTENING_PATH = "/discovery/listening"
ADDRESS_UNTRUSTED = "untrusted-certificate"
ADDRESS_INVALID = "invalid"
PORT_TAKEN_REASON = "local port already in use"
PORT_TAKEN_MIN = 2
PORT_TAKEN_LINE = (
    " forwards could not start because their local ports are already in use, most likely by "
    "forwards left over from an earlier run. Stop those old forwards, then run portdeck up again."
)
PORT_TAKEN_HINT = (
    " Switching PORTDECK_UP_END_LEFTOVERS on makes the next portdeck up end the forwards an "
    "earlier run recorded."
)
PORT_TAKEN_ELEMENT = f'<p id="portdeck-port-taken" class="{BANNER_CLASS}"></p>\n'
FOOTER_SERVE = "portdeck serve"
FOOTER_UP = "portdeck up"
FOOTER_ADDRESS_AT = "__ADDRESS__"
FOOTER_ELEMENT = f"<footer>{FOOTER_SERVE} http://{FOOTER_ADDRESS_AT}/</footer>\n"
CATALOG_HEADING = "<h2>portdeck services</h2>\n"
CATALOG_OPEN = '<section id="portdeck-catalog">\n'
SUMMARY_SERVICES = "services: "
SUMMARY_RUNNING = ", running: "
FILTER_LABEL = "filter by name or namespace"
FILTER_ELEMENT = f'<label>{FILTER_LABEL} <input id="portdeck-filter" type="text"></label>\n'
FILTER_SCRIPT = (
    '<script id="portdeck-filter-script">\n'
    'const filterInput = document.getElementById("portdeck-filter");\n'
    "const CATALOG_NO_MATCH_OPEN = " + json.dumps(CATALOG_NO_MATCH_OPEN) + ";\n"
    "const CATALOG_NO_MATCH_CLOSE = " + json.dumps(CATALOG_NO_MATCH_CLOSE) + ";\n"
    "function showCatalogEmpty() {\n"
    "  const rows = [...catalogRows()];\n"
    "  const none = rows.length === 0;\n"
    "  document.getElementById(" + json.dumps(EMPTY_CARD_ID) + ")\n"
    '    .toggleAttribute("hidden", !none);\n'
    '  document.querySelector("#portdeck-catalog table").toggleAttribute("hidden", none);\n'
    "  document.getElementById(" + json.dumps(CATALOG_EMPTY_ID) + ").textContent =\n"
    '    !none && rows.every((row) => row.hidden)\n'
    '      ? CATALOG_NO_MATCH_OPEN + filterInput.value.trim() + CATALOG_NO_MATCH_CLOSE\n'
    '      : "";\n'
    "}\n"
    "function filterCatalog() {\n"
    "  const query = filterInput.value.trim().toLowerCase();\n"
    "  catalogRows().forEach((row) => {\n"
    '    const name = catalogCell(row, "service").textContent.toLowerCase();\n'
    '    const namespace = (catalogCell(row, "namespace")?.textContent ?? "").toLowerCase();\n'
    "    row.hidden = !(name.includes(query) || namespace.includes(query));\n"
    "    const next = row.nextElementSibling;\n"
    "    if (next !== null && next.dataset.removeRow !== undefined) {\n"
    "      next.hidden = row.hidden;\n"
    "    }\n"
    "  });\n"
    "  showCatalogEmpty();\n"
    "}\n"
    'filterInput.addEventListener("input", filterCatalog);\n'
    "showCatalogEmpty();\n"
    "</script>\n"
)
SUMMARY_ELEMENT = f'<span id="{SUMMARY_ID}">__SUMMARY__</span>\n'
SERVICES_HEAD_OPEN = f'<div id="{SERVICES_HEAD_ID}">\n'
SERVICES_HEAD = SERVICES_HEAD_OPEN + CATALOG_HEADING + SUMMARY_ELEMENT + "</div>\n"
TOOLBAR_OPEN = f'<div id="{TOOLBAR_ID}">\n'
TOOLBAR_CLOSE = "</div>\n"
RAIL_HIDE = "Hide sections"
RAIL_SHOW = "Show sections"
RAIL_HEADING = "<h1>portdeck</h1>\n"
RAIL_ICON = (
    '<svg aria-hidden="true" focusable="false" viewBox="0 0 16 16" width="16" height="16" '
    'fill="currentColor"><rect x="2" y="3" width="12" height="2"></rect>'
    '<rect x="2" y="7" width="12" height="2"></rect>'
    '<rect x="2" y="11" width="12" height="2"></rect></svg>'
)
RAIL_LABEL = "Sections"
TAB_SERVICES_ID = "portdeck-tab-services"
TAB_DISCOVERY_ID = "portdeck-tab-discovery"
PANEL_SERVICES_ID = "portdeck-panel-services"
PANEL_DISCOVERY_ID = "portdeck-panel-discovery"
PANEL_CLASS = "portdeck-panel"
TAB_STEPS = {"ArrowUp": -1, "ArrowLeft": -1, "ArrowDown": 1, "ArrowRight": 1}
TAB_ADDRESS = {TAB_SERVICES_ID: "services", TAB_DISCOVERY_ID: "discovery"}
ADDRESS_KEYS = ("context", "namespace", "view", "tab")
SHELL_OPEN = '<div id="portdeck-shell">\n'
RAIL_AT = "__RAIL__\n"
SERVICES_PANEL_OPEN = (
    f'<div class="{PANEL_CLASS}" role="tabpanel" id="{PANEL_SERVICES_ID}" '
    f'aria-labelledby="{TAB_SERVICES_ID}">\n'
)
DISCOVERY_PANEL_OPEN = (
    f'<div class="{PANEL_CLASS}" role="tabpanel" id="{PANEL_DISCOVERY_ID}" '
    f'aria-labelledby="{TAB_DISCOVERY_ID}" hidden>\n'
)
DISCOVERY_INTRO = "Find services in a cluster and add them to portdeck services."
DISCOVERY_HEAD = (
    f'<h2 id="{DISCOVERY_HEADING_ID}">{TAB_DISCOVERY_LABEL}</h2>\n'
    f'<div id="{DISCOVERY_INTRO_ID}">{DISCOVERY_INTRO}</div>\n'
)
PANEL_CLOSE = "</div>\n"
DISCOVERY_SETTINGS = (
    "PORTDECK_DISCOVERY_CONTEXTS",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_PAGE_DISCOVERY",
)
DISCOVERY_EMPTY = (
    "nothing to discover yet: start portdeck with portdeck up, with "
    + DISCOVERY_SETTINGS[0]
    + " naming the contexts to list and "
    + DISCOVERY_SETTINGS[1]
    + " and "
    + DISCOVERY_SETTINGS[2]
    + " not off"
)
DISCOVERY_EMPTY_LINE = f'<div id="{DISCOVERY_EMPTY_ID}">{DISCOVERY_EMPTY}</div>\n'
RAIL_SCRIPT = (
    '<script id="portdeck-rail-script">\n'
    "const RAIL_HIDE = " + json.dumps(RAIL_HIDE) + ";\n"
    "const RAIL_SHOW = " + json.dumps(RAIL_SHOW) + ";\n"
    "const TAB_STEPS = new Map(Object.entries(" + json.dumps(TAB_STEPS) + "));\n"
    "const TAB_ADDRESS = new Map(Object.entries(" + json.dumps(TAB_ADDRESS) + "));\n"
    "const ADDRESS_KEYS = " + json.dumps(ADDRESS_KEYS) + ";\n"
    'const railToggle = document.getElementById("portdeck-rail-toggle");\n'
    'const railBody = document.getElementById("portdeck-rail-body");\n'
    "const railTabs = [...document.querySelectorAll('#portdeck-rail button[role=\"tab\"]')];\n"
    "function selectTab(tab) {\n"
    "  railTabs.forEach((t) => {\n"
    "    const on = t === tab;\n"
    '    t.setAttribute("aria-selected", on ? "true" : "false");\n'
    '    t.setAttribute("tabindex", on ? "0" : "-1");\n'
    '    document.getElementById(t.getAttribute("aria-controls"))\n'
    '      .toggleAttribute("hidden", !on);\n'
    "  });\n"
    "}\n"
    "const openedAddress = new URLSearchParams(window.location.hash.slice(1));\n"
    "let heldAddress = new URLSearchParams();\n"
    "for (const key of ADDRESS_KEYS) {\n"
    "  if (openedAddress.get(key) !== null) {\n"
    "    heldAddress.set(key, openedAddress.get(key));\n"
    "  }\n"
    "}\n"
    "const pageReplaceState = window.history.replaceState.bind(window.history);\n"
    "function recordAddress(changes) {\n"
    "  const next = new URLSearchParams();\n"
    "  for (const key of ADDRESS_KEYS) {\n"
    "    const value = key in changes ? changes[key] : heldAddress.get(key);\n"
    "    if (value !== null) {\n"
    "      next.set(key, value);\n"
    "    }\n"
    "  }\n"
    "  heldAddress = next;\n"
    '  pageReplaceState(null, "", "#" + next);\n'
    "}\n"
    "function keepAddress() {\n"
    '  const held = "#" + heldAddress;\n'
    '  if (held === "#" || window.location.hash === held) {\n'
    "    return;\n"
    "  }\n"
    '  pageReplaceState(window.history.state, "", held);\n'
    "}\n"
    "function namedTab(recorded) {\n"
    '  return railTabs.find((t) => TAB_ADDRESS.get(t.id) === recorded.get("tab"));\n'
    "}\n"
    "function followAddress() {\n"
    "  const named = namedTab(new URLSearchParams(window.location.hash.slice(1)));\n"
    "  if (named !== undefined) {\n"
    "    chooseTab(named);\n"
    "  }\n"
    "  keepAddress();\n"
    "}\n"
    'for (const name of ["replaceState", "pushState"]) {\n'
    "  const write = window.history[name].bind(window.history);\n"
    "  window.history[name] = (...args) => {\n"
    "    write(...args);\n"
    "    followAddress();\n"
    "  };\n"
    "}\n"
    'window.addEventListener("hashchange", followAddress);\n'
    'window.addEventListener("popstate", followAddress);\n'
    "function chooseTab(tab) {\n"
    "  selectTab(tab);\n"
    "  recordAddress({ tab: TAB_ADDRESS.get(tab.id) });\n"
    "}\n"
    "function restoreTab() {\n"
    "  const recorded = new URLSearchParams(window.location.hash.slice(1));\n"
    "  const named = namedTab(recorded);\n"
    '  const listed = recorded.has("context") && recorded.has("namespace");\n'
    "  selectTab(named ?? document.getElementById(listed ? "
    + json.dumps(TAB_DISCOVERY_ID)
    + " : "
    + json.dumps(TAB_SERVICES_ID)
    + "));\n"
    "}\n"
    'document.addEventListener("DOMContentLoaded", restoreTab);\n'
    "railTabs.forEach((tab, i) => {\n"
    '  tab.addEventListener("click", () => chooseTab(tab));\n'
    '  tab.addEventListener("keydown", (event) => {\n'
    "    const n = railTabs.length;\n"
    '    const ends = new Map([["Home", 0], ["End", n - 1]]);\n'
    "    const step = TAB_STEPS.get(event.key);\n"
    "    const to = step !== undefined ? (i + step + n) % n : ends.get(event.key);\n"
    "    if (to === undefined) {\n"
    "      return;\n"
    "    }\n"
    "    event.preventDefault();\n"
    "    chooseTab(railTabs[to]);\n"
    "    railTabs[to].focus();\n"
    "  });\n"
    "});\n"
    'railToggle.addEventListener("click", () => {\n'
    '  const open = railToggle.getAttribute("aria-expanded") === "true";\n'
    '  railBody.toggleAttribute("hidden", open);\n'
    '  railToggle.setAttribute("aria-expanded", open ? "false" : "true");\n'
    '  railToggle.setAttribute("aria-label", open ? RAIL_SHOW : RAIL_HIDE);\n'
    "});\n"
    "</script>\n"
)
PAGE_VIEWPORT = '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
PAGE_ICON = (
    '<link rel="icon" href="data:image/svg+xml,'
    "%3Csvg%20xmlns=%27http://www.w3.org/2000/svg%27%20viewBox=%270%200%2016%2016%27%3E"
    "%3Crect%20width=%2716%27%20height=%2716%27%20rx=%273%27%20fill=%27%232f6f9f%27/%3E"
    '%3C/svg%3E">\n'
)
VIEWER_OPTIONS = {
    "defaultRequestBodyView": "form",
    "telemetry": False,
    "withDefaultFonts": False,
    "persistAuth": False,
    "agent": {"disabled": True},
    "showDeveloperTools": "never",
}
VIEW_SCRIPT = (
    '<script id="portdeck-view-script">\n'
    "const CATALOG_VIEW = " + json.dumps(CATALOG_VIEW) + ";\n"
    "const viewParts = new Map();\n"
    "async function viewService(c) {\n"
    "  const text = outcomes.get(c.slug) ?? null;\n"
    "  if (text === null) {\n"
    "    return;\n"
    "  }\n"
    "  recordAddress({ view: c.slug });\n"
    "  showReference(configs.map((d) => d.slug === c.slug ? text : null));\n"
    "  await null;\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "  document.getElementById(" + json.dumps(VIEWER_HEADING_ID) + ").scrollIntoView();\n"
    "}\n"
    "function viewPart(c) {\n"
    "  if (!viewParts.has(c.slug)) {\n"
    '    const button = document.createElement("button");\n'
    '    button.type = "button";\n'
    "    button.textContent = CATALOG_VIEW;\n"
    '    button.setAttribute("aria-label", CATALOG_VIEW + " " + c.slug);\n'
    '    button.addEventListener("click", () => viewService(c));\n'
    '    const part = document.createElement("span");\n'
    '    part.dataset.part = "view";\n'
    '    part.append(" ", button);\n'
    "    viewParts.set(c.slug, part);\n"
    "  }\n"
    "  return viewParts.get(c.slug);\n"
    "}\n"
    "function showView(row, c) {\n"
    "  const part = viewPart(c);\n"
    "  if ((outcomes.get(c.slug) ?? null) === null) {\n"
    "    part.remove();\n"
    "  } else if (part.parentElement === null) {\n"
    '    catalogCell(row, "document").append(part);\n'
    "  }\n"
    "}\n"
    "</script>\n"
)
HISTORY_ID = "portdeck-history"
HISTORY_NONE = "no calls yet: nothing was sent to this service since portdeck started"
HISTORY_UNANSWERED = " (no answer from the service)"
HISTORY_SEND = "send again"
HISTORY_INEXACT = (
    "this call cannot be sent again exactly: only part of it was kept, or the page cannot send it "
    "unchanged"
)
HISTORY_NOTE = (
    "headers are not kept: one typed for this call is not sent again, and a JSON body is sent as "
    "application/json"
)
HISTORY_ANSWERED = "answered with status "
HISTORY_REDIRECT = "answered with a redirect, which was not followed"
HISTORY_SECTION = (
    f'<section id="{HISTORY_ID}" hidden>\n'
    f'<h2 id="{HISTORY_ID}-heading">{HISTORY_LABEL}</h2>\n'
    f'<div id="{HISTORY_ID}-view"></div>\n'
    "</section>\n"
)
HISTORY_SCRIPT = (
    '<script id="portdeck-history-script">\n'
    "const HISTORY_LABEL = " + json.dumps(HISTORY_LABEL) + ";\n"
    "const HISTORY_NONE = " + json.dumps(HISTORY_NONE) + ";\n"
    "const HISTORY_UNANSWERED = " + json.dumps(HISTORY_UNANSWERED) + ";\n"
    "const HISTORY_SEND = " + json.dumps(HISTORY_SEND) + ";\n"
    "const HISTORY_INEXACT = " + json.dumps(HISTORY_INEXACT) + ";\n"
    "const HISTORY_NOTE = " + json.dumps(HISTORY_NOTE) + ";\n"
    "const HISTORY_ANSWERED = " + json.dumps(HISTORY_ANSWERED) + ";\n"
    "const HISTORY_REDIRECT = " + json.dumps(HISTORY_REDIRECT) + ";\n"
    "const REFUSED_HEADER = " + json.dumps(REFUSED_HEADER) + ";\n"
    'const historySection = document.getElementById("portdeck-history");\n'
    'const historyHeading = document.getElementById("portdeck-history-heading");\n'
    'const historyView = document.getElementById("portdeck-history-view");\n'
    "let historyOpened = null;\n"
    "function historyElement(tag, text) {\n"
    "  const element = document.createElement(tag);\n"
    "  element.textContent = text;\n"
    "  return element;\n"
    "}\n"
    "function historyButton(text, press) {\n"
    '  const button = historyElement("button", text);\n'
    '  button.type = "button";\n'
    '  button.addEventListener("click", () => press(button));\n'
    "  return button;\n"
    "}\n"
    "function historyAnswer() {\n"
    '  const answer = document.createElement("p");\n'
    + ANSWER_LIVE_SCRIPT +
    "  return answer;\n"
    "}\n"
    "function historyClose() {\n"
    "  historyOpened = null;\n"
    "  historyView.replaceChildren();\n"
    '  historySection.toggleAttribute("hidden", true);\n'
    "}\n"
    "function historyRequest(slug, call) {\n"
    "  if (!call.exact) {\n"
    "    return null;\n"
    "  }\n"
    '  const address = "/proxy/" + encodeURIComponent(slug) + call.path\n'
    '    + (call.query === "" ? "" : "?" + call.query);\n'
    '  const init = { method: call.method, redirect: "manual" };\n'
    '  if (call.body !== "") {\n'
    "    init.body = call.body;\n"
    "    try {\n"
    "      JSON.parse(call.body);\n"
    '      init.headers = { "Content-Type": "application/json" };\n'
    "    } catch (error) {}\n"
    "  }\n"
    "  try {\n"
    "    const url = new URL(new Request(address, init).url);\n"
    "    return url.pathname + url.search === address ? { address, init } : null;\n"
    "  } catch (error) {\n"
    "    return null;\n"
    "  }\n"
    "}\n"
    "async function historySend(request, button, answer, shown = null) {\n"
    "  button.disabled = true;\n"
    '  answer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(request.address, request.init);\n"
    "    if (response.headers.has(REFUSED_HEADER)) {\n"
    '      answer.textContent = (await response.text()).split("\\n")[0];\n'
    '    } else if (response.type === "opaqueredirect") {\n'
    "      answer.textContent = HISTORY_REDIRECT;\n"
    "    } else {\n"
    "      answer.textContent = HISTORY_ANSWERED + response.status;\n"
    "      if (shown !== null) {\n"
    '        const received = [...response.headers].map(([name, value]) => name + ": " + value);\n'
    '        shown.append(historyElement("p", "headers:"), historyElement("pre", received.join("\\n")),\n'
    '          historyElement("p", "body:"), historyElement("pre", await response.text()));\n'
    "      }\n"
    "    }\n"
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  button.disabled = false;\n"
    "}\n"
    "function historyChoose(slug, call, chosen) {\n"
    "  chosen.replaceChildren();\n"
    '  for (const part of ["method", "path", "query", "body"]) {\n'
    '    const shown = historyElement("pre", call[part]);\n'
    "    shown.dataset.history = part;\n"
    '    chosen.append(historyElement("p", part + (call[part] === "" ? ": none" : ":")), shown);\n'
    "  }\n"
    "  const request = historyRequest(slug, call);\n"
    "  if (request === null) {\n"
    '    chosen.append(historyElement("p", HISTORY_INEXACT));\n'
    "    return;\n"
    "  }\n"
    "  const answer = historyAnswer();\n"
    "  chosen.append(\n"
    '    historyElement("p", HISTORY_NOTE),\n'
    "    historyButton(HISTORY_SEND, (button) => historySend(request, button, answer)), answer);\n"
    "}\n"
    "async function historyOpen(slug) {\n"
    "  const answer = historyAnswer();\n"
    '  const listed = document.createElement("ul");\n'
    '  const chosen = document.createElement("div");\n'
    "  historyOpened = slug;\n"
    '  historyHeading.textContent = HISTORY_LABEL + ": " + slug;\n'
    "  historyView.replaceChildren(answer, listed, chosen);\n"
    '  historySection.toggleAttribute("hidden", false);\n'
    "  historySection.scrollIntoView();\n"
    "  try {\n"
    '    const response = await customFetch("/calls/" + encodeURIComponent(slug));\n'
    "    if (!response.ok) {\n"
    '      answer.textContent = (await response.text()).split("\\n")[0];\n'
    "      return;\n"
    "    }\n"
    "    const calls = await response.json();\n"
    '    answer.textContent = calls.length === 0 ? HISTORY_NONE : "";\n'
    "    for (const call of calls) {\n"
    '      const item = document.createElement("li");\n'
    "      item.append(historyButton(\n"
    '        call.method + " " + call.path + " " + call.status\n'
    '          + (call.answered ? "" : HISTORY_UNANSWERED),\n'
    "        () => historyChoose(slug, call, chosen)));\n"
    "      listed.append(item);\n"
    "    }\n"
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "}\n"
    "function showRowButton(row, c, name, label, open) {\n"
    '  const cell = catalogCell(row, "document");\n'
    "  if (cell.querySelector('span[data-part=\"' + name + '\"]') !== null) {\n"
    "    return;\n"
    "  }\n"
    "  const button = historyButton(label, () => open(c.slug));\n"
    '  button.setAttribute("aria-label", label + " " + c.slug);\n'
    '  const part = document.createElement("span");\n'
    "  part.dataset.part = name;\n"
    '  part.append(" ", button);\n'
    "  cell.append(part);\n"
    "}\n"
    "</script>\n"
)
FREE_ID = "portdeck-free"
FREE_SEND = "send"
FREE_NOTE = (
    "sent once, exactly as typed, or not at all; the browser adds its own headers, such as accept "
    "and user-agent; typed headers are kept nowhere"
)
FREE_BAD_PATH = (
    "not sent: the path must start with / and be percent-encoded, with no ?, # or dot segment"
)
FREE_BAD_QUERY = "not sent: the query must be percent-encoded, with no #"
FREE_BAD_BODY = "not sent: a GET or HEAD request cannot carry a body"
FREE_BAD_HEADER = "not sent: a header the page cannot send exactly as typed: "
FREE_NO_NAME = "each line must be name: value"
# Names a browser drops or replaces, with those the relay drops; user-agent is one some browsers
# replace silently.
FREE_HEADER_REFUSED = REQUEST_DROP | frozenset(
    {
        "accept-charset",
        "accept-encoding",
        "access-control-request-headers",
        "access-control-request-method",
        "access-control-request-private-network",
        "cookie2",
        "date",
        "dnt",
        "expect",
        "set-cookie",
        "user-agent",
        "via",
    }
)
FREE_HEADER_REFUSED_PREFIXES = (*REQUEST_DROP_PREFIXES, "proxy-")
FREE_FIELD = 'autocomplete="off" spellcheck="false"'
FREE_SECTION = (
    f'<section id="{FREE_ID}" hidden>\n'
    f'<h2 id="{FREE_ID}-heading">{FREE_LABEL}</h2>\n'
    f'<label>method <select id="{FREE_ID}-method" autocomplete="off">'
    + "".join(f'<option value="{method}">{method}</option>' for method in PROXY_METHODS)
    + "</select></label>\n"
    f'<label>path <input id="{FREE_ID}-path" type="text" {FREE_FIELD}></label>\n'
    f'<label>query <input id="{FREE_ID}-query" type="text" {FREE_FIELD}></label>\n'
    f'<label>headers, one name: value per line <textarea id="{FREE_ID}-headers" rows="4" '
    f"{FREE_FIELD}></textarea></label>\n"
    f'<label>body <textarea id="{FREE_ID}-body" rows="6" {FREE_FIELD}></textarea></label>\n'
    f"<div>{FREE_NOTE}</div>\n"
    f'<button type="button" id="{FREE_ID}-send">{FREE_SEND}</button>\n'
    f'<p id="{FREE_ID}-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    f'<div id="{FREE_ID}-view"></div>\n'
    "</section>\n"
)
FREE_SCRIPT = (
    '<script id="portdeck-free-script">\n'
    "const FREE_LABEL = " + json.dumps(FREE_LABEL) + ";\n"
    "const FREE_BAD_PATH = " + json.dumps(FREE_BAD_PATH) + ";\n"
    "const FREE_BAD_QUERY = " + json.dumps(FREE_BAD_QUERY) + ";\n"
    "const FREE_BAD_BODY = " + json.dumps(FREE_BAD_BODY) + ";\n"
    "const FREE_BAD_HEADER = " + json.dumps(FREE_BAD_HEADER) + ";\n"
    "const FREE_NO_NAME = " + json.dumps(FREE_NO_NAME) + ";\n"
    "const FREE_REFUSED = " + json.dumps(sorted(FREE_HEADER_REFUSED)) + ";\n"
    "const FREE_REFUSED_PREFIXES = " + json.dumps(FREE_HEADER_REFUSED_PREFIXES) + ";\n"
    "const FREE_UNFILLED = " + json.dumps(sorted(UNFILLED_HEADER)) + ";\n"
    'const freePart = (part) => document.getElementById("portdeck-free-" + part);\n'
    'const freeSection = document.getElementById("portdeck-free");\n'
    "let freeOpened = null;\n"
    "function freeReset(slug) {\n"
    "  freeOpened = slug;\n"
    '  freePart("heading").textContent = FREE_LABEL + ": " + slug;\n'
    '  freePart("method").value = "GET";\n'
    '  for (const part of ["path", "query", "headers", "body"]) {\n'
    '    freePart(part).value = "";\n'
    "  }\n"
    '  freePart("answer").textContent = "";\n'
    '  freePart("view").replaceChildren();\n'
    '  freeSection.toggleAttribute("hidden", slug === null);\n'
    "}\n"
    "function freeOpen(slug) {\n"
    "  if (freeOpened !== slug) {\n"
    "    freeReset(slug);\n"
    "  }\n"
    "  freeSection.scrollIntoView();\n"
    "}\n"
    "function freeHeaders(text) {\n"
    '  return text.split("\\n").filter((line) => line !== "").map((line) => {\n'
    '    const at = line.indexOf(":");\n'
    "    const value = line.slice(at + 1);\n"
    "    return [line.slice(0, Math.max(at, 0)), "
    'value.startsWith(" ") ? value.slice(1) : value];\n'
    "  });\n"
    "}\n"
    "function freeHeaderGoes([name, value], headers) {\n"
    "  const lower = name.toLowerCase();\n"
    "  if (FREE_REFUSED.includes(lower) "
    "|| FREE_REFUSED_PREFIXES.some((p) => lower.startsWith(p))\n"
    "    || FREE_UNFILLED.includes(value.toLowerCase())\n"
    '    || [...value].some((c) => c < " " || c > "~")\n'
    "    || headers.filter(([other]) => other.toLowerCase() === lower).length > 1) {\n"
    "    return false;\n"
    "  }\n"
    "  try {\n"
    '    return new Request("/", { headers: [[name, value]] }).headers.get(name) === value;\n'
    "  } catch (error) {\n"
    "    return false;\n"
    "  }\n"
    "}\n"
    "function freeRequest(slug) {\n"
    '  const [method, path, query, body] = ["method", "path", "query", "body"]\n'
    "    .map((part) => freePart(part).value);\n"
    '  const headers = freeHeaders(freePart("headers").value);\n'
    '  const at = "/proxy/" + encodeURIComponent(slug) + path;\n'
    '  const search = query === "" ? "" : "?" + query;\n'
    "  const url = new URL(at + search, window.location.origin);\n"
    '  if (!path.startsWith("/") || url.pathname !== at) {\n'
    "    return { refusal: FREE_BAD_PATH };\n"
    "  }\n"
    "  if (url.search !== search) {\n"
    "    return { refusal: FREE_BAD_QUERY };\n"
    "  }\n"
    "  const bad = headers.find((header) => !freeHeaderGoes(header, headers));\n"
    "  if (bad !== undefined) {\n"
    '    return { refusal: FREE_BAD_HEADER + (bad[0] === "" ? FREE_NO_NAME : bad[0]) };\n'
    "  }\n"
    '  const init = { method, headers, redirect: "manual", cache: "no-store" };\n'
    '  if (body !== "") {\n'
    '    if (method === "GET" || method === "HEAD") {\n'
    "      return { refusal: FREE_BAD_BODY };\n"
    "    }\n"
    "    init.body = new TextEncoder().encode(body);\n"
    "  }\n"
    "  return { address: at + search, init };\n"
    "}\n"
    'freePart("send").addEventListener("click", () => {\n'
    "  const request = freeRequest(freeOpened);\n"
    '  freePart("answer").textContent = request.refusal ?? "";\n'
    "  if (request.refusal === undefined) {\n"
    "    const answer = historyAnswer();\n"
    '    const shown = document.createElement("div");\n'
    '    freePart("view").replaceChildren(answer, shown);\n'
    '    historySend(request, freePart("send"), answer, shown);\n'
    "  }\n"
    "});\n"
    "</script>\n"
)
PAGE = (
    "<!doctype html>\n"
    '<html lang="en">\n'
    '<meta charset="utf-8">\n' + PAGE_VIEWPORT +
    '<meta name="referrer" content="no-referrer">\n'
    '<meta name="portdeck-token" content="__TOKEN__">\n' + PAGE_ICON +
    "<title>portdeck</title>\n" + PAGE_STYLE + SHELL_OPEN + RAIL_AT + RAIL_SCRIPT
    + SERVICES_PANEL_OPEN +
    '<section id="portdeck-catalog">\n' + SERVICES_HEAD + PORT_TAKEN_ELEMENT + TOOLBAR_OPEN
    + FILTER_ELEMENT + TOOLBAR_CLOSE
    + f'<table aria-describedby="{SUMMARY_ID}">\n'
    "<thead><tr>"
    + "".join(
        f'<th scope="col">{CATALOG_LABELS[c]}</th>'
        for c in CATALOG_COLUMNS[: CATALOG_COLUMNS.index("action")]
    )
    + "</tr></thead>\n"
    "<tbody>__CATALOG__</tbody>\n"
    "</table>\n" + EMPTY_CARD_ELEMENT + CATALOG_EMPTY_ELEMENT +
    "</section>\n" + HISTORY_SECTION + FREE_SECTION + VIEWER_HEADING + VIEWER_EMPTY_ELEMENT +
    '<div id="app"></div>\n' + PANEL_CLOSE +
    '<script id="portdeck-config" type="application/json">__CONFIG__</script>\n'
    f'<script src="{VIEWER_ROUTE}" integrity="{SCALAR_INTEGRITY}"></script>\n'
    "<script>\n"
    'const configs = JSON.parse(document.getElementById("portdeck-config").textContent);\n'
    "const token = document.querySelector('meta[name=\"portdeck-token\"]').content;\n"
    "function customFetch(input, init) {\n"
    "  const request = new Request(input, init);\n"
    "  if (new URL(request.url).origin === window.location.origin) {\n"
    "    request.headers.set(" + json.dumps(TOKEN_HEADER) + ", token);\n"
    "    request.headers.set(" + json.dumps(REQUEST_HEADER) + ', "1");\n'
    "  }\n"
    "  return window.fetch(request);\n"
    "}\n"
    "const LOAD_EVERY_MS = " + str(LOAD_EVERY_MS) + ";\n"
    "const LOAD_ATTEMPTS = " + str(LOAD_ATTEMPTS) + ";\n"
    "const LOAD_UNREACHABLE = " + json.dumps(LOAD_UNREACHABLE) + ";\n"
    "const LOAD_GAVE_UP = " + json.dumps(LOAD_GAVE_UP) + ";\n"
    "const reasons = new Map();\n"
    "const outcomes = new Map();\n"
    "function showReason(c, reason) {\n"
    "  reasons.set(c.slug, reason);\n"
    "}\n"
    "async function loadDocument(c) {\n"
    "  if (c.noDocument === true) {\n"
    "    return null;\n"
    "  }\n"
    "  let reason = LOAD_UNREACHABLE;\n"
    "  for (let attempt = 1; attempt <= LOAD_ATTEMPTS; attempt++) {\n"
    "    reason = LOAD_UNREACHABLE;\n"
    "    try {\n"
    '      const response = await customFetch("/spec/" + encodeURIComponent(c.slug));\n'
    "      if (response.ok) {\n"
    "        c.basePath = response.headers.get(" + json.dumps(BASE_PATH_HEADER) + ') ?? "";\n'
    "        return await response.text();\n"
    "      }\n"
    '      reason = (await response.text()).split("\\n")[0];\n'
    "      if (response.status !== 502) {\n"
    "        showReason(c, reason);\n"
    "        return null;\n"
    "      }\n"
    "    } catch (error) {}\n"
    "    showReason(c, reason);\n"
    "    if (c.address === true) {\n"
    "      return null;\n"
    "    }\n"
    "    if (attempt < LOAD_ATTEMPTS) {\n"
    "      await new Promise((resolve) => setTimeout(resolve, LOAD_EVERY_MS));\n"
    "    }\n"
    "  }\n"
    "  showReason(c, reason + LOAD_GAVE_UP);\n"
    "  return null;\n"
    "}\n"
    "const viewerEmpty = document.getElementById(" + json.dumps(VIEWER_EMPTY_ID) + ");\n"
    "let reference = null;\n"
    "function showReference(documents) {\n"
    "  const loaded = configs.flatMap(({ url, basePath, ...c }, i) =>\n"
    "    documents[i] === null ? [] : [{ ...c, servers: [{ url: c.servers[0].url + basePath }],\n"
    "      content: documents[i], customFetch }]);\n"
    '  const first = loaded.findIndex((c) => c.slug === heldAddress.get("view"));\n'
    "  if (first > 0) {\n"
    "    loaded.unshift(...loaded.splice(first, 1));\n"
    "  }\n"
    '  viewerEmpty.toggleAttribute("hidden", loaded.length > 0);\n'
    "  if (loaded.length === 0) {\n"
    "    return;\n"
    "  }\n"
    "  if (reference === null) {\n"
    '    reference = Scalar.createApiReference("#app", loaded);\n'
    "  } else {\n"
    "    reference.updateConfiguration(loaded);\n"
    "  }\n"
    "}\n"
    "async function retryDocument(c) {\n"
    "  outcomes.delete(c.slug);\n"
    "  outcomes.set(c.slug, await loadDocument(c));\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
    "document.getElementById(" + json.dumps(EMPTY_CARD_BUTTON_ID) + ")?.addEventListener(\n"
    '  "click", () => chooseTab(document.getElementById(' + json.dumps(TAB_DISCOVERY_ID) + ")));\n"
    "if (configs.length === 0) {\n"
    '  viewerEmpty.toggleAttribute("hidden", true);\n'
    "} else {\n"
    "  configs.forEach(async (c) => {\n"
    "    outcomes.set(c.slug, await loadDocument(c));\n"
    "    showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "  });\n"
    "}\n"
    "</script>\n"
    + VIEW_SCRIPT + HISTORY_SCRIPT + FREE_SCRIPT +
    '<script id="portdeck-catalog-script">\n'
    "const CATALOG_EVERY_MS = " + str(CATALOG_EVERY_MS) + ";\n"
    "const CATALOG_LOADING = " + json.dumps(CATALOG_LOADING) + ";\n"
    "const CATALOG_LOADED = " + json.dumps(CATALOG_LOADED) + ";\n"
    "const CATALOG_NOT_LOADED = " + json.dumps(CATALOG_NOT_LOADED) + ";\n"
    "const CATALOG_BLANK = " + json.dumps(CATALOG_BLANK) + ";\n"
    "const NO_DOCUMENT_MARK = " + json.dumps(NO_DOCUMENT_MARK) + ";\n"
    "const CATALOG_RUNNING = " + json.dumps(CATALOG_RUNNING) + ";\n"
    "const FORWARD_PHRASES = " + json.dumps(FORWARD_PHRASES) + ";\n"
    "const ADDRESS_ANSWERING = " + json.dumps(ADDRESS_ANSWERING) + ";\n"
    "const ADDRESS_NOT_ANSWERING = " + json.dumps(ADDRESS_NOT_ANSWERING) + ";\n"
    "const CATALOG_LOAD_AGAIN = " + json.dumps(CATALOG_LOAD_AGAIN) + ";\n"
    "const OPERATION_METHODS = " + json.dumps(list(OPERATION_METHODS)) + ";\n"
    "const PORT_TAKEN_REASON = " + json.dumps(PORT_TAKEN_REASON) + ";\n"
    "const PORT_TAKEN_MIN = " + str(PORT_TAKEN_MIN) + ";\n"
    "const PORT_TAKEN_LINE = " + json.dumps(PORT_TAKEN_LINE) + ";\n"
    "const PORT_TAKEN_HINT = __PORT_TAKEN_HINT__;\n"
    "const SUMMARY_SERVICES = " + json.dumps(SUMMARY_SERVICES) + ";\n"
    "const SUMMARY_RUNNING = " + json.dumps(SUMMARY_RUNNING) + ";\n"
    "const CATALOG_COLUMNS = " + json.dumps(list(CATALOG_COLUMNS)) + ";\n"
    "const CATALOG_LABELS = " + json.dumps(CATALOG_LABELS) + ";\n"
    "const counts = new Map();\n"
    "const forwardStates = new Map();\n"
    "const againButtons = new Map();\n"
    "let catalogTimer = null;\n"
    "function catalogRows() {\n"
    '  return [...document.querySelectorAll("#portdeck-catalog tbody tr")]\n'
    "    .filter((row) => row.dataset.removeRow === undefined);\n"
    "}\n"
    "function catalogCell(row, column) {\n"
    "  return row.querySelector('td[data-col=\"' + column + '\"]');\n"
    "}\n"
    "function configRows() {\n"
    "  const rows = new Map(\n"
    '    catalogRows().map((row) => [catalogCell(row, "service").textContent, row]));\n'
    "  return configs.map((c) => rows.get(c.slug));\n"
    "}\n"
    "function catalogPart(row, column, part) {\n"
    "  return catalogCell(row, column).querySelector('span[data-part=\"' + part + '\"]');\n"
    "}\n"
    "function wordsSpan(text) {\n"
    '  const span = document.createElement("span");\n'
    '  span.setAttribute("title", text);\n'
    '  span.append(...text.split(" ").flatMap((word) => {\n'
    '    const part = document.createElement("span");\n'
    '    part.setAttribute("class", "portdeck-word");\n'
    "    part.textContent = word;\n"
    '    return [" ", part];\n'
    "  }).slice(1));\n"
    "  return span;\n"
    "}\n"
    "function labelCells(row) {\n"
    '  for (const cell of row.querySelectorAll("td[data-col]")) {\n'
    "    cell.dataset.label = CATALOG_LABELS[cell.dataset.col];\n"
    "  }\n"
    "}\n"
    "catalogRows().forEach(labelCells);\n"
    "function showSummary() {\n"
    "  const running = configs.filter(\n"
    "    (c) => forwardStates.get(c.slug) === CATALOG_RUNNING).length;\n"
    '  document.getElementById("portdeck-summary").textContent =\n'
    "    SUMMARY_SERVICES + catalogRows().length + SUMMARY_RUNNING + running;\n"
    "}\n"
    "function showCounts() {\n"
    "  document.querySelector("
    + json.dumps(f'span[class="{TAB_COUNT_CLASS}"]')
    + ").textContent =\n"
    "    String(catalogRows().length);\n"
    "  showSummary();\n"
    "}\n"
    "function loadAgain(c) {\n"
    "  if (outcomes.get(c.slug) !== null) {\n"
    "    return;\n"
    "  }\n"
    "  retryDocument(c);\n"
    "  showDocuments();\n"
    "}\n"
    "function againButton(c) {\n"
    "  if (!againButtons.has(c.slug)) {\n"
    '    const button = document.createElement("button");\n'
    '    button.type = "button";\n'
    "    button.textContent = CATALOG_LOAD_AGAIN;\n"
    '    button.addEventListener("click", () => loadAgain(c));\n'
    "    againButtons.set(c.slug, button);\n"
    "  }\n"
    "  return againButtons.get(c.slug);\n"
    "}\n"
    "function operationCount(text) {\n"
    "  try {\n"
    "    const paths = JSON.parse(text).paths;\n"
    '    if (paths === null || typeof paths !== "object") {\n'
    "      return 0;\n"
    "    }\n"
    "    return Object.values(paths).reduce((n, item) => n + (\n"
    '      item !== null && typeof item === "object"\n'
    "        ? OPERATION_METHODS.filter((m) => Object.hasOwn(item, m)).length\n"
    "        : 0), 0);\n"
    "  } catch (error) {\n"
    "    return 0;\n"
    "  }\n"
    "}\n"
    "function showDocuments() {\n"
    "  if (historyOpened !== null && configs.every((c) => c.slug !== historyOpened)) {\n"
    "    historyClose();\n"
    "  }\n"
    "  if (freeOpened !== null && configs.every((c) => c.slug !== freeOpened)) {\n"
    "    freeReset(null);\n"
    "  }\n"
    "  const rows = configRows();\n"
    "  configs.forEach((c, i) => {\n"
    "    const documentCell = catalogPart(rows[i], \"document\", \"outcome\");\n"
    "    const countCell = catalogPart(rows[i], \"document\", \"count\");\n"
    '    showRowButton(rows[i], c, "history", HISTORY_LABEL, historyOpen);\n'
    '    showRowButton(rows[i], c, "free", FREE_LABEL, freeOpen);\n'
    "    showView(rows[i], c);\n"
    "    if (c.noDocument === true) {\n"
    "      documentCell.textContent = NO_DOCUMENT_MARK;\n"
    "      countCell.textContent = CATALOG_BLANK;\n"
    "      return;\n"
    "    }\n"
    "    if (!outcomes.has(c.slug)) {\n"
    "      documentCell.textContent = CATALOG_LOADING;\n"
    "      countCell.textContent = CATALOG_BLANK;\n"
    "      return;\n"
    "    }\n"
    "    const text = outcomes.get(c.slug);\n"
    "    if (text === null) {\n"
    "      documentCell.replaceChildren(\n"
    '        wordsSpan(CATALOG_NOT_LOADED + reasons.get(c.slug)), " ", againButton(c));\n'
    "      countCell.textContent = CATALOG_BLANK;\n"
    "      return;\n"
    "    }\n"
    "    if (!counts.has(c.slug)) {\n"
    "      counts.set(c.slug, operationCount(text));\n"
    "    }\n"
    "    documentCell.textContent = CATALOG_LOADED;\n"
    "    countCell.textContent = String(counts.get(c.slug));\n"
    "  });\n"
    "}\n"
    "async function refreshCatalog() {\n"
    "  try {\n"
    '    const response = await customFetch("/status");\n'
    "    if (response.ok) {\n"
    "      const report = new Map((await response.json()).map((entry) => [entry.name, entry]));\n"
    "      const rows = configRows();\n"
    "      configs.forEach((c, i) => {\n"
    "        const entry = report.get(c.slug);\n"
    "        if (entry !== undefined) {\n"
    "          const forwardCell = catalogCell(rows[i], \"forward\");\n"
    "          const stateSpan = catalogPart(rows[i], \"forward\", \"state\");\n"
    "          stateSpan.textContent = FORWARD_PHRASES[entry.state] ?? entry.state;\n"
    "          forwardCell.setAttribute(\"title\", entry.state);\n"
    "          const reasonSpan = catalogPart(rows[i], \"forward\", \"reason\");\n"
    "          reasonSpan.replaceChildren(wordsSpan(entry.reason));\n"
    "          const turned = entry.state === CATALOG_RUNNING\n"
    "            && forwardStates.get(c.slug) !== CATALOG_RUNNING;\n"
    "          forwardStates.set(c.slug, entry.state);\n"
    "          if (turned && outcomes.get(c.slug) === null) {\n"
    "            retryDocument(c);\n"
    "          }\n"
    "          if (rows[i].dataset.kind === \"address\") {\n"
    "            const answering = entry.state === CATALOG_RUNNING;\n"
    "            const known = answering\n"
    "              || FORWARD_PHRASES[entry.state] === ADDRESS_NOT_ANSWERING;\n"
    "            stateSpan.textContent = answering ? ADDRESS_ANSWERING\n"
    "              : (known ? ADDRESS_NOT_ANSWERING : CATALOG_BLANK);\n"
    "            if (!known) {\n"
    "              reasonSpan.textContent = CATALOG_BLANK;\n"
    "              forwardCell.removeAttribute(\"title\");\n"
    "            }\n"
    "          }\n"
    "        }\n"
    "      });\n"
    "      const taken = configs.filter(\n"
    "        (c) => report.get(c.slug)?.reason === PORT_TAKEN_REASON).length;\n"
    "      document.getElementById(\"portdeck-port-taken\").textContent = taken >= PORT_TAKEN_MIN\n"
    "        ? taken + PORT_TAKEN_LINE + PORT_TAKEN_HINT : \"\";\n"
    "      showSummary();\n"
    "    }\n"
    "  } catch (error) {}\n"
    "  showDocuments();\n"
    "  clearTimeout(catalogTimer);\n"
    "  catalogTimer = setTimeout(refreshCatalog, CATALOG_EVERY_MS);\n"
    "}\n"
    "if (configs.length > 0) {\n"
    "  refreshCatalog();\n"
    "}\n"
    "</script>\n"
    + FILTER_SCRIPT
)


CONTROL_SCRIPT = (
    '<script id="portdeck-forward-script">\n'
    "const CONTROL_NEXT = " + json.dumps(CONTROL_NEXT) + ";\n"
    "async function pressForward(button) {\n"
    "  const action = button.dataset.action;\n"
    "  const answer = button.nextElementSibling;\n"
    "  button.disabled = true;\n"
    "  delete answer.dataset.started;\n"
    "  delete answer.dataset.requested;\n"
    "  try {\n"
    "    const response = await customFetch(\n"
    '      "/forward/" + encodeURIComponent(button.dataset.service) + "/" + action,\n'
    '      { method: "POST" });\n'
    '    answer.replaceChildren(wordsSpan((await response.text()).split("\\n")[0]));\n'
    "    if (response.ok) {\n"
    "      button.dataset.action = CONTROL_NEXT[action];\n"
    "      button.textContent = CONTROL_NEXT[action];\n"
    '      button.setAttribute("aria-label",\n'
    '        CONTROL_NEXT[action] + " " + button.dataset.service);\n'
    "      answer.dataset.requested = action;\n"
    '      if (action === "start") {\n'
    '        answer.dataset.started = "1";\n'
    "      }\n"
    "    }\n"
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  button.disabled = false;\n"
    "}\n"
    'document.querySelectorAll("#portdeck-catalog button[data-action]").forEach((button) =>\n'
    '  button.addEventListener("click", () => pressForward(button)));\n'
    "</script>\n"
)


START_ALL_SCRIPT = (
    '<script id="portdeck-start-all-script">\n'
    "const START_ALL_PATH = " + json.dumps(START_ALL_PATH) + ";\n"
    "const START_ALL_REFUSED = " + json.dumps(START_ALL_REFUSED) + ";\n"
    "function startAllAnswer(control, text, ok) {\n"
    "  const answer = control.nextElementSibling;\n"
    "  delete answer.dataset.started;\n"
    "  delete answer.dataset.requested;\n"
    "  answer.replaceChildren(wordsSpan(text));\n"
    "  if (ok) {\n"
    '    control.dataset.action = "stop";\n'
    '    control.textContent = "stop";\n'
    '    control.setAttribute("aria-label", "stop " + control.dataset.service);\n'
    '    answer.dataset.requested = "start";\n'
    '    answer.dataset.started = "1";\n'
    "  }\n"
    "}\n"
    "async function startAllIdle(button) {\n"
    '  const controls = document.querySelectorAll("#portdeck-catalog button[data-action]");\n'
    "  button.disabled = true;\n"
    "  try {\n"
    '    const response = await customFetch(START_ALL_PATH, { method: "POST" });\n'
    "    if (response.ok) {\n"
    "      const report = new Map((await response.json()).map((entry) => [entry.name, entry]));\n"
    "      controls.forEach((control) => {\n"
    "        const entry = report.get(control.dataset.service);\n"
    "        if (entry !== undefined) {\n"
    "          startAllAnswer(control, entry.answer, entry.outcome !== START_ALL_REFUSED);\n"
    "        }\n"
    "      });\n"
    "    } else {\n"
    '      const text = (await response.text()).split("\\n")[0];\n'
    "      controls.forEach((control) => startAllAnswer(control, text, false));\n"
    "    }\n"
    "  } catch (error) {\n"
    "    controls.forEach((control) => startAllAnswer(control, LOAD_UNREACHABLE, false));\n"
    "  }\n"
    "  button.disabled = false;\n"
    "}\n"
    "const startAll = document.getElementById(" + json.dumps(START_ALL_HOOK) + ");\n"
    'startAll.addEventListener("click", () => startAllIdle(startAll));\n'
    "</script>\n"
)


CONTROL_FOLLOW_AT = "            retryDocument(c);\n          }\n"
CONTROL_FOLLOW = (
    "          const control = rows[i].querySelector(\"button[data-action]\");\n"
    "          if (control !== null && !control.disabled) {\n"
    "            const action = " + json.dumps(list(CONTROL_RUNNING))
    + ".includes(entry.state) ? \"stop\" : \"start\";\n"
    "            control.dataset.action = action;\n"
    "            control.textContent = action;\n"
    '            control.setAttribute("aria-label", action + " " + control.dataset.service);\n'
    "            const marker = rows[i].querySelector(\"span[data-forward-state]\");\n"
    "            if (marker !== null) {\n"
    "              const on = action === \"stop\";\n"
    "              marker.dataset.forwardState = on ? " + json.dumps(FORWARD_HOOK_ON) + " : "
    + json.dumps(FORWARD_HOOK_OFF) + ";\n"
    "              marker.textContent = on ? " + json.dumps(FORWARD_MARK_ON) + " : "
    + json.dumps(FORWARD_MARK_OFF) + ";\n"
    "            }\n"
    "            const answer = control.nextElementSibling;\n"
    '            if (answer.dataset.started === "1" && action === "start") {\n'
    "              delete answer.dataset.started;\n"
    "              delete answer.dataset.requested;\n"
    "              answer.replaceChildren(wordsSpan(" + json.dumps(CONTROL_ENDED) + " + entry.reason));\n"
    "            }\n"
    "            const settled = " + json.dumps(CONTROL_SETTLED) + ";\n"
    "            if (Object.hasOwn(settled, answer.dataset.requested)\n"
    "              && settled[answer.dataset.requested] === entry.state) {\n"
    "              delete answer.dataset.requested;\n"
    '              answer.textContent = "";\n'
    "            }\n"
    "          }\n"
)


GATE_LOAD_AT = (
    "} else {\n"
    "  configs.forEach(async (c) => {\n"
    "    outcomes.set(c.slug, await loadDocument(c));\n"
    "    showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "  });\n"
    "}\n"
)
GATE_LOAD = "}\n"
GATE_POLL_AT = 'customFetch("/status")'
GATE_POLL = 'customFetch("/status", statusLimit())'
GATE_START_AT = "if (configs.length > 0) {\n  refreshCatalog();\n}\n"
GATE_START = (
    "const GATE_UNREAD = " + json.dumps(GATE_UNREAD) + ";\n"
    "const STATUS_READ_LIMIT_MS = " + str(STATUS_READ_LIMIT_MS) + ";\n"
    "function statusLimit() {\n"
    "  return { signal: AbortSignal.timeout(STATUS_READ_LIMIT_MS) };\n"
    "}\n"
    "async function gateDocuments(gated = configs) {\n"
    "  let report = null;\n"
    "  try {\n"
    '    const response = await customFetch("/status", statusLimit());\n'
    "    if (response.ok) {\n"
    "      report = new Map((await response.json()).map((entry) => [entry.name, entry]));\n"
    "    }\n"
    "  } catch (error) {}\n"
    "  gated.forEach((c) => {\n"
    "    const entry = report === null ? undefined : report.get(c.slug);\n"
    "    if (entry === undefined) {\n"
    "      forwardStates.delete(c.slug);\n"
    "    } else {\n"
    "      forwardStates.set(c.slug, entry.state);\n"
    "    }\n"
    "    if (entry !== undefined && entry.state === CATALOG_RUNNING) {\n"
    "      retryDocument(c);\n"
    "    } else {\n"
    "      showReason(c, entry === undefined ? GATE_UNREAD : entry.reason);\n"
    "      outcomes.set(c.slug, null);\n"
    "    }\n"
    "  });\n"
    "}\n"
    "if (configs.length > 0) {\n"
    "  gateDocuments();\n"
    "  refreshCatalog();\n"
    "}\n"
)
JOIN_ROW = (
    "const JOIN_OPTIONS = " + json.dumps(VIEWER_OPTIONS) + ";\n"
    "const JOIN_READ_ONLY = " + json.dumps(" " + READ_ONLY_MARK) + ";\n"
    "const JOIN_REASON = " + json.dumps(REASON_NOT_STARTED) + ";\n"
    "let polling = configs.length > 0;\n"
    "function joinPart(part, text) {\n"
    '  const span = document.createElement("span");\n'
    "  span.dataset.part = part;\n"
    "  span.textContent = text;\n"
    "  return span;\n"
    "}\n"
    "function joinControl(cell, name) {\n"
    '  const marker = document.createElement("span");\n'
    "  marker.dataset.forwardState = " + json.dumps(FORWARD_HOOK_OFF) + ";\n"
    "  marker.textContent = " + json.dumps(FORWARD_MARK_OFF) + ";\n"
    '  const button = document.createElement("button");\n'
    '  button.type = "button";\n'
    "  button.dataset.service = name;\n"
    '  button.dataset.action = "start";\n'
    '  button.setAttribute("aria-label", "start " + name);\n'
    '  button.textContent = "start";\n'
    '  button.addEventListener("click", () => pressForward(button));\n'
    '  const answer = document.createElement("span");\n'
    '  answer.setAttribute("class", "portdeck-forward-answer");\n'
    + ANSWER_LIVE_SCRIPT +
    '  cell.replaceChildren(marker, " ", button, " ", answer);\n'
    "}\n"
    "function joinRow(row, entry) {\n"
    "  const at = encodeURIComponent(entry.name);\n"
    "  const c = {\n"
    '    title: entry.name + " (" + entry.environment + ")"\n'
    '      + (entry.readOnly === false ? "" : JOIN_READ_ONLY),\n'
    "    slug: entry.name,\n"
    '    url: window.location.origin + "/spec/" + at,\n'
    '    servers: [{ url: window.location.origin + "/proxy/" + at }],\n'
    "    ...JOIN_OPTIONS,\n"
    "  };\n"
    "  if (entry.noDocument === true) {\n"
    "    c.noDocument = true;\n"
    "  }\n"
    "  if (entry.address !== undefined) {\n"
    "    c.address = true;\n"
    "  }\n"
    '  catalogCell(row, "forward").replaceChildren(\n'
    '    joinPart("state", CATALOG_BLANK), " ", joinPart("reason", CATALOG_BLANK));\n'
    '  catalogCell(row, "document").replaceChildren(\n'
    '    joinPart("outcome", c.noDocument === true ? NO_DOCUMENT_MARK : CATALOG_BLANK),\n'
    '    " ", joinPart("count", CATALOG_BLANK));\n'
    '  const control = catalogCell(row, "action");\n'
    "  if (control !== null && c.address === true) {\n"
    "    control.replaceChildren();\n"
    "  } else if (control !== null) {\n"
    "    joinControl(control, c.slug);\n"
    "  }\n"
    "  for (let i = configs.length - 1; i >= 0; i -= 1) {\n"
    "    if (configs[i].slug === c.slug) {\n"
    "      configs.splice(i, 1);\n"
    "    }\n"
    "  }\n"
    "  configs.push(c);\n"
    "  forwardStates.delete(c.slug);\n"
    "  againButtons.delete(c.slug);\n"
    "  viewParts.delete(c.slug);\n"
    "  dropDocument(c, JOIN_REASON);\n"
    "  if (c.address === true) {\n"
    "    outcomes.delete(c.slug);\n"
    "    gateDocuments([c]);\n"
    "  }\n"
    "  if (!polling) {\n"
    "    polling = true;\n"
    "    setTimeout(refreshCatalog, 0);\n"
    "  }\n"
    "}\n"
)
REFUSED_ROW_AT = "    const text = outcomes.get(c.slug);\n    if (text === null) {\n"
REFUSED_ROW = (
    "      const state = forwardStates.get(c.slug);\n"
    "      if (state !== undefined && state !== CATALOG_RUNNING\n"
    "        && rows[i].dataset.kind !== \"address\") {\n"
    "        const start = rows[i].querySelector('button[data-action=\"start\"]') !== null;\n"
    "        documentCell.replaceChildren(wordsSpan(" + json.dumps(REFUSED_ROW_LINE) + " + state\n"
    "          + (start ? " + json.dumps(REFUSED_ROW_START) + ' : "")));\n'
    "        countCell.textContent = CATALOG_BLANK;\n"
    "        return;\n"
    "      }\n"
)
DROP_LOAD_AT = (
    "async function retryDocument(c) {\n"
    "  outcomes.delete(c.slug);\n"
    "  outcomes.set(c.slug, await loadDocument(c));\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
)
DROP_LOAD = (
    "const loads = new Map();\n"
    "async function retryDocument(c) {\n"
    "  const load = (loads.get(c.slug) ?? 0) + 1;\n"
    "  loads.set(c.slug, load);\n"
    "  outcomes.delete(c.slug);\n"
    "  const text = await loadDocument(c);\n"
    "  if (loads.get(c.slug) !== load) {\n"
    "    return;\n"
    "  }\n"
    "  outcomes.set(c.slug, text);\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
)
DROP_SHOW_AT = "  if (loaded.length === 0) {\n    return;\n  }\n"
DROP_SHOW = '  document.getElementById("app").hidden = loaded.length === 0;\n'
DROP_LEFT_AT = "        if (entry !== undefined) {\n"
DROP_LEFT = (
    "          if (entry.state !== CATALOG_RUNNING\n"
    "            && forwardStates.get(c.slug) === CATALOG_RUNNING) {\n"
    "            dropDocument(c, entry.reason);\n"
    "          }\n"
)
DROP_DOCUMENT_AT = "const againButtons = new Map();\n"
DROP_DOCUMENT = (
    "function dropDocument(c, reason) {\n"
    "  loads.set(c.slug, (loads.get(c.slug) ?? 0) + 1);\n"
    "  reasons.set(c.slug, reason);\n"
    "  outcomes.set(c.slug, null);\n"
    "  counts.delete(c.slug);\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
)
LISTING_COUNT_ID = "portdeck-listing-count"
LISTING_COUNT = "listed: {n}, already added: {m}"
LISTING_OPEN = '<section id="portdeck-listing">\n'
LISTING_HEADING = "<h2>list services in a namespace</h2>\n"
LISTING_SCRIPT = (
    '<script id="portdeck-listing-script">\n'
    "async function listServices() {\n"
    '  const context = document.getElementById("portdeck-listing-context").value;\n'
    '  const namespace = document.getElementById("portdeck-listing-namespace").value;\n'
    '  const answer = document.getElementById("portdeck-listing-answer");\n'
    '  const rows = document.getElementById("portdeck-listing-rows");\n'
    "  const countLine = document.getElementById(" + json.dumps(LISTING_COUNT_ID) + ");\n"
    "  rows.replaceChildren();\n"
    '  answer.textContent = "";\n'
    '  countLine.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    "      " + json.dumps(DISCOVERY_PATH) + ' + "?" + new URLSearchParams({ context, namespace }));\n'
    "    if (!response.ok) {\n"
    '      answer.textContent = (await response.text()).split("\\n")[0];\n'
    "      return;\n"
    "    }\n"
    "    recordAddress({ context, namespace });\n"
    "    let added = 0;\n"
    "    for (const entry of await response.json()) {\n"
    '      const texts = typeof entry === "string"\n'
    "        ? [entry, CATALOG_BLANK]\n"
    "        : [entry.name, entry.readiness ?? entry.reason,\n"
    "          entry.registered === true ? " + json.dumps(LISTING_REGISTERED) + ' : ""];\n'
    '      const row = document.createElement("tr");\n'
    "      for (const text of texts) {\n"
    '        const cell = document.createElement("td");\n'
    "        cell.textContent = text;\n"
    "        row.append(cell);\n"
    "      }\n"
    "      rows.append(row);\n"
    "      added += texts[2] === " + json.dumps(LISTING_REGISTERED) + " ? 1 : 0;\n"
    "    }\n"
    "    countLine.textContent = " + json.dumps(LISTING_COUNT) + "\n"
    '      .replace("{n}", String(rows.children.length)).replace("{m}", String(added));\n'
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "}\n"
    'document.getElementById("portdeck-listing-run").addEventListener("click", listServices);\n'
    "function restoreListing() {\n"
    '  const recorded = new URLSearchParams(window.location.hash.slice(1));\n'
    '  const context = recorded.get("context") ?? "";\n'
    '  const namespace = recorded.get("namespace") ?? "";\n'
    '  const choice = document.getElementById("portdeck-listing-context");\n'
    '  const known = [...choice.querySelectorAll("option")].some((o) => o.value === context);\n'
    '  if (namespace === "" || !known) {\n'
    "    return;\n"
    "  }\n"
    "  choice.value = context;\n"
    '  document.getElementById("portdeck-listing-namespace").value = namespace;\n'
    "  listServices();\n"
    "}\n"
    "restoreListing();\n"
    "</script>\n"
)
NAMESPACES_SCRIPT = (
    '<script id="portdeck-namespaces-script">\n'
    'const namespaceChoices = document.createElement("datalist");\n'
    'namespaceChoices.setAttribute("id", ' + json.dumps(NAMESPACES_LIST_ID) + ");\n"
    'document.getElementById("portdeck-listing").append(namespaceChoices);\n'
    'document.getElementById("portdeck-listing-namespace")\n'
    '  .setAttribute("list", ' + json.dumps(NAMESPACES_LIST_ID) + ");\n"
    "async function listNamespaces() {\n"
    '  const choice = document.getElementById("portdeck-listing-context");\n'
    "  const context = choice.value;\n"
    '  const answer = document.getElementById("portdeck-listing-answer");\n'
    "  namespaceChoices.replaceChildren();\n"
    '  answer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    "      " + json.dumps(NAMESPACES_PATH) + ' + "?" + new URLSearchParams({ context }));\n'
    "    if (choice.value !== context) {\n"
    "      return;\n"
    "    }\n"
    "    if (!response.ok) {\n"
    '      answer.textContent = (await response.text()).split("\\n")[0];\n'
    "      return;\n"
    "    }\n"
    "    for (const name of await response.json()) {\n"
    '      const option = document.createElement("option");\n'
    '      option.setAttribute("value", name);\n'
    "      namespaceChoices.append(option);\n"
    "    }\n"
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "}\n"
    'document.getElementById("portdeck-listing-context")\n'
    '  .addEventListener("change", listNamespaces);\n'
    "</script>\n"
)
CONTEXTS_SECTION = (
    f'<section id="{CONTEXTS_ID}">\n'
    f"<h2>{CONTEXTS_HEADING}</h2>\n"
    f'<table><tbody id="{CONTEXTS_ID}-rows"></tbody></table>\n'
    f'<div id="{CONTEXTS_ID}-preview"></div>\n'
    f'<p id="{CONTEXTS_ID}-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    "</section>\n"
)
CONTEXTS_SCRIPT = (
    f'<script id="{CONTEXTS_ID}-script">\n'
    "const CONTEXT_MARKS = " + json.dumps(CONTEXT_MARKS) + ";\n"
    'const contextRows = document.getElementById("portdeck-contexts-rows");\n'
    'const contextPreview = document.getElementById("portdeck-contexts-preview");\n'
    'const contextAnswer = document.getElementById("portdeck-contexts-answer");\n'
    "let contextBusy = false;\n"
    "async function contextRequest(path, body) {\n"
    '  contextAnswer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(path, body === undefined\n"
    '      ? undefined : { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      return await response.json();\n"
    "    }\n"
    '    contextAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "  } catch (error) {\n"
    "    contextAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "function contextButton(label, press) {\n"
    '  const button = document.createElement("button");\n'
    '  button.type = "button";\n'
    "  button.textContent = label;\n"
    '  button.addEventListener("click", async () => {\n'
    "    if (contextBusy) {\n"
    "      return;\n"
    "    }\n"
    "    contextBusy = true;\n"
    "    contextPreview.replaceChildren();\n"
    "    await press();\n"
    "    contextBusy = false;\n"
    "  });\n"
    "  return button;\n"
    "}\n"
    "async function listContexts() {\n"
    "  const entries = await contextRequest(" + json.dumps(CONTEXTS_PATH) + ");\n"
    "  if (entries === null) {\n"
    "    return;\n"
    "  }\n"
    '  const choice = document.getElementById("portdeck-listing-context");\n'
    '  const offered = [...choice.querySelectorAll("option")]\n'
    '    .map((o) => o.getAttribute("value"));\n'
    "  contextRows.replaceChildren();\n"
    "  for (const { name, mark } of entries) {\n"
    '    const row = document.createElement("tr");\n'
    "    row.dataset.contextMark = mark;\n"
    '    const [named, marked, action] = [0, 1, 2].map(() => document.createElement("td"));\n'
    "    named.textContent = name;\n"
    "    marked.textContent = CONTEXT_MARKS[mark];\n"
    "    if (mark === " + json.dumps(CONTEXT_NEITHER) + ") {\n"
    "      const add = contextButton("
    + json.dumps(CONTEXT_ADD_LABEL) + ", () => previewContext(name));\n"
    '      add.setAttribute("aria-label", ' + json.dumps(CONTEXT_ADD_LABEL + " ") + " + name);\n"
    "      action.append(add);\n"
    "    }\n"
    "    row.append(named, marked, action);\n"
    "    contextRows.append(row);\n"
    "    if (mark === " + json.dumps(CONTEXT_ALLOWED) + " && !offered.includes(name)) {\n"
    '      const option = document.createElement("option");\n'
    '      option.setAttribute("value", name);\n'
    "      option.textContent = name;\n"
    "      choice.append(option);\n"
    "    }\n"
    "  }\n"
    "  if (entries.length === 0) {\n"
    "    contextAnswer.textContent = " + json.dumps(CONTEXTS_NONE) + ";\n"
    "  }\n"
    "}\n"
    "async function previewContext(name) {\n"
    "  const shown = await contextRequest("
    + json.dumps(CONTEXT_PREVIEW_PATH) + ", { context: name });\n"
    "  if (shown === null) {\n"
    "    return;\n"
    "  }\n"
    "  if (!shown.changes) {\n"
    "    await contextDone(" + json.dumps(CONTEXT_UNCHANGED) + ", shown);\n"
    "    return;\n"
    "  }\n"
    '  const lines = document.createElement("pre");\n'
    '  lines.textContent = (shown.old === null ? "" : "- " + shown.old + "\\n")\n'
    '    + "+ " + shown.new;\n'
    "  contextPreview.append(lines, contextButton(\n"
    "    " + json.dumps(CONTEXT_CONFIRM_LABEL) + " + name,\n"
    "    () => applyContext(name, shown.proof)));\n"
    '  contextAnswer.textContent = shown.note ?? "";\n'
    "}\n"
    "async function applyContext(name, proof) {\n"
    "  const written = await contextRequest(\n"
    "    " + json.dumps(CONTEXT_APPLY_PATH) + ", { context: name, proof });\n"
    "  if (written !== null) {\n"
    "    await contextDone(" + json.dumps(CONTEXT_ADDED) + ", written);\n"
    "  }\n"
    "}\n"
    "async function contextDone(done, answer) {\n"
    "  await listContexts();\n"
    "  contextAnswer.textContent = [done + answer.context, answer.note, contextAnswer.textContent]\n"
    '    .filter((part) => part).join("; ");\n'
    "}\n"
    "listContexts();\n"
    "</script>\n"
)

LISTING_ROW_START = '      const row = document.createElement("tr");\n'
LISTING_SELECT_CELL = "      row.append(selectCell(texts, context, namespace));\n"
LISTING_READ_AT = "    recordAddress({ context, namespace });\n"
LISTING_READ = (
    "    rows.dataset.read = response.headers.get(" + json.dumps(SERVICES_READ_HEADER) + ') ?? "";\n'
)

ACCESS_READ_ONLY = "read-only"
ACCESS_READ_WRITE = "read-write"
ACCESS_LABEL = "access"
WRITE_METHODS = tuple(m for m in PROXY_METHODS if m not in READ_ONLY_METHODS)
WRITE_CONFIRM_LABEL = "allow write methods: " + ", ".join(WRITE_METHODS)
WRITE_UNTICKED = "read-write needs the write-methods box ticked; nothing was sent"
ACCESS_PIECE_JS = (
    "((prefix) => {\n"
    '  const choice = document.getElementById(prefix + "-access");\n'
    '  const box = document.getElementById(prefix + "-write");\n'
    '  const line = document.getElementById(prefix + "-write-line");\n'
    "  const readWrite = () => choice.value === " + json.dumps(ACCESS_READ_WRITE) + ";\n"
    "  const piece = {\n"
    "    choice,\n"
    "    readWrite,\n"
    "    clear: () => { box.checked = false; },\n"
    "    refusal: () => (readWrite() && box.checked !== true\n"
    "      ? " + json.dumps(WRITE_UNTICKED) + " : null),\n"
    "  };\n"
    '  choice.addEventListener("change", () => {\n'
    "    piece.clear();\n"
    '    line.toggleAttribute("hidden", !readWrite());\n'
    "  });\n"
    "  return piece;\n"
    "})"
)


def _access_markup(prefix: str) -> str:
    """One access choice, read-only first and selected, then the write-method box, hidden until
    read-write is chosen; ids prefix-access, prefix-write-line and prefix-write."""
    return (
        f'<label>{ACCESS_LABEL} <select id="{prefix}-access">'
        f'<option value="{ACCESS_READ_ONLY}" selected>{ACCESS_READ_ONLY}</option>'
        f'<option value="{ACCESS_READ_WRITE}">{ACCESS_READ_WRITE}</option></select></label>\n'
        f'<div id="{prefix}-write-line" hidden><label><input type="checkbox" '
        f'id="{prefix}-write" data-write-confirm="1"> {WRITE_CONFIRM_LABEL}</label></div>\n'
    )


def _access_js(prefix: str) -> str:
    """The access piece over _access_markup(prefix), as one JS expression."""
    return ACCESS_PIECE_JS + "(" + json.dumps(prefix) + ")"


ADD_OPEN = '<section id="portdeck-add">\n'
ADD_HEADING = "<h2>add a service</h2>\n"
ADD_PREVIEW_PATH = "/services/preview"
ADD_CONFIRM_PATH = "/services/add"
ADD_INPUT_TYPES = {"text": "text", "port": "number"}
REQUIRED_MARKUP = 'required aria-required="true"'
ADD_NOTE_ID = "portdeck-add-note"
ADD_FOLD = "<details>\n"
ADD_SUMMARY = "add a service by hand"
ADD_FOLD_OPEN = "<details open>\n"
ADD_SECTION = (
    ADD_OPEN
    + ADD_HEADING
    + ADD_FOLD
    + f"<summary>{ADD_SUMMARY}</summary>\n"
    + "".join(
        f'<label>{FIELD_LABELS[key]}{REQUIRED_MARK} <input data-field="{key}" '
        f'data-label="{FIELD_LABELS[key]}" type="{ADD_INPUT_TYPES[kind]}" {REQUIRED_MARKUP}>'
        "</label>\n"
        for key, _, kind in FIELDS
        if key != "readOnly"
    )
    + _access_markup("portdeck-add")
    + '<button type="button" id="portdeck-add-preview">preview</button>\n'
    + '<pre id="portdeck-add-entry"></pre>\n'
    + f'<p id="{ADD_NOTE_ID}">{ADD_ENABLE_NOTE}</p>\n'
    + f'<button type="button" aria-describedby="{ADD_NOTE_ID}" '
    'id="portdeck-add-confirm" disabled>add</button>\n'
    + f'<p id="portdeck-add-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    + "</details>\n"
    + "</section>\n"
)
ADD_SECTION_OPEN = ADD_SECTION.replace(ADD_FOLD, ADD_FOLD_OPEN, 1)
ADD_SCRIPT = (
    '<script id="portdeck-add-script">\n'
    "const ADD_PREVIEW_PATH = " + json.dumps(ADD_PREVIEW_PATH) + ";\n"
    "const ADD_CONFIRM_PATH = " + json.dumps(ADD_CONFIRM_PATH) + ";\n"
    "const ADD_DONE = " + json.dumps(ADD_DONE) + ";\n"
    "const ADD_MISSING_ONE = " + json.dumps(ADD_MISSING_ONE) + ";\n"
    "const ADD_MISSING_MANY = " + json.dumps(ADD_MISSING_MANY) + ";\n"
    "const ADD_READ_ONLY = " + json.dumps(" " + READ_ONLY_MARK) + ";\n"
    'const addInputs = document.querySelectorAll("#portdeck-add input[data-field]");\n'
    'const addEntry = document.getElementById("portdeck-add-entry");\n'
    'const addConfirm = document.getElementById("portdeck-add-confirm");\n'
    'const addAnswer = document.getElementById("portdeck-add-answer");\n'
    "const addAccess = " + _access_js("portdeck-add") + ";\n"
    "let previewed = null;\n"
    "function addReset() {\n"
    "  previewed = null;\n"
    "  addConfirm.disabled = true;\n"
    '  addEntry.textContent = "";\n'
    "}\n"
    "function addRow(entry) {\n"
    '  const row = document.createElement("tr");\n'
    '  const width = document.querySelectorAll("#portdeck-catalog thead th").length;\n'
    "  const texts = {\n"
    "    namespace: entry.namespace, service: entry.name,\n"
    '    environment: entry.environment + (entry.readOnly === false ? "" : ADD_READ_ONLY) };\n'
    "  for (const column of CATALOG_COLUMNS.slice(0, width)) {\n"
    '    const cell = document.createElement("td");\n'
    "    cell.dataset.col = column;\n"
    "    cell.dataset.label = CATALOG_LABELS[column];\n"
    '    if (column === "environment") {\n'
    "      cell.append(wordsSpan(texts.environment));\n"
    "    } else {\n"
    "      cell.textContent = texts[column] ?? CATALOG_BLANK;\n"
    "    }\n"
    '    if (column === "namespace" || column === "service") {\n'
    '      cell.setAttribute("title", cell.textContent);\n'
    "    }\n"
    "    row.append(cell);\n"
    "  }\n"
    '  document.querySelector("#portdeck-catalog tbody").append(row);\n'
    "  showCatalogEmpty();\n"
    "  showCounts();\n"
    "  return row;\n"
    "}\n"
    "function addServiceRow(entry) {\n"
    "  const row = addRow(entry);\n"
    '  if (typeof joinRow === "function") {\n'
    "    joinRow(row, entry);\n"
    "  }\n"
    "  return row;\n"
    "}\n"
    "async function addSend(path, body) {\n"
    '  addAnswer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    '      path, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      return response;\n"
    "    }\n"
    '    addAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "  } catch (error) {\n"
    "    addAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "async function addPreview() {\n"
    "  addReset();\n"
    "  const missing = [];\n"
    "  addInputs.forEach((input) => {\n"
    '    if (input.value === "") {\n'
    "      missing.push(input.dataset.label);\n"
    "    }\n"
    "  });\n"
    "  if (missing.length > 0) {\n"
    "    addAnswer.textContent =\n"
    '      (missing.length === 1 ? ADD_MISSING_ONE : ADD_MISSING_MANY) + missing.join(", ");\n'
    "    return;\n"
    "  }\n"
    "  const entry = {};\n"
    "  addInputs.forEach((input) => {\n"
    '    if (input.value !== "") {\n'
    "      entry[input.dataset.field] =\n"
    '        input.type === "number" ? Number(input.value) : input.value;\n'
    "    }\n"
    "  });\n"
    "  const refused = addAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    addAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const body = { entry };\n"
    "  if (addAccess.readWrite()) {\n"
    "    entry.readOnly = false;\n"
    "    body.confirmWrite = true;\n"
    "  }\n"
    "  const response = await addSend(ADD_PREVIEW_PATH, body);\n"
    "  if (response !== null) {\n"
    "    const shown = await response.json();\n"
    "    previewed = { entry, proof: shown.proof };\n"
    "    if (body.confirmWrite === true) {\n"
    "      previewed.confirmWrite = true;\n"
    "    }\n"
    "    addEntry.textContent = shown.entry;\n"
    "    addConfirm.disabled = false;\n"
    "  }\n"
    "}\n"
    "async function addConfirmed() {\n"
    "  const refused = addAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    addAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const sent = previewed;\n"
    "  addReset();\n"
    "  if (sent === null) {\n"
    "    return;\n"
    "  }\n"
    "  const response = await addSend(ADD_CONFIRM_PATH, sent);\n"
    "  if (response !== null) {\n"
    '    addAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "    if (addAnswer.textContent === ADD_DONE + sent.entry.name) {\n"
    "      addServiceRow(sent.entry);\n"
    "    }\n"
    "  }\n"
    "}\n"
    'document.getElementById("portdeck-add-preview").addEventListener("click", addPreview);\n'
    'addConfirm.addEventListener("click", addConfirmed);\n'
    'addInputs.forEach((input) => input.addEventListener("input", addReset));\n'
    'addInputs.forEach((input) => input.addEventListener("input", addAccess.clear));\n'
    'addAccess.choice.addEventListener("change", addReset);\n'
    "</script>\n"
)

SOURCE_ID = "portdeck-source"
SOURCE_CHOICE_ID = "portdeck-source-choice"
SOURCE_KUBERNETES = "kubernetes"
SOURCE_ADDRESS = "address"
SOURCE_LABELS = {SOURCE_KUBERNETES: "Kubernetes cluster", SOURCE_ADDRESS: "Address (URL)"}
SOURCE_HEADING = "<h2>service source</h2>\n"
SOURCE_LABEL = "find services in"
ADDRESS_ADD_ID = "portdeck-add-address"
ADDRESS_LIST_ID = "portdeck-add-address-list"
SOURCE_SECTIONS = {
    SOURCE_KUBERNETES: (
        CONTEXTS_ID,
        "portdeck-listing",
        "portdeck-press-off",
        "portdeck-batch",
        "portdeck-add",
    ),
    SOURCE_ADDRESS: (ADDRESS_ADD_ID, ADDRESS_LIST_ID),
}
SOURCE_SECTION = (
    f'<section id="{SOURCE_ID}">\n'
    + SOURCE_HEADING
    + f'<label>{SOURCE_LABEL} <select id="{SOURCE_CHOICE_ID}">'
    + "".join(f'<option value="{k}">{v}</option>' for k, v in SOURCE_LABELS.items())
    + "</select></label>\n"
    + "</section>\n"
)
ADDRESS_KEYS_AT = "const ADDRESS_KEYS = " + json.dumps(ADDRESS_KEYS) + ";\n"
ADDRESS_KEYS_SOURCE = "const ADDRESS_KEYS = " + json.dumps((*ADDRESS_KEYS, "source")) + ";\n"
SOURCE_DEFAULT_AT = "__SOURCE_DEFAULT__"
SOURCE_SCRIPT = (
    '<script id="portdeck-source-script">\n'
    "const SOURCE_SECTIONS = new Map(Object.entries(" + json.dumps(SOURCE_SECTIONS) + "));\n"
    "const SOURCE_DEFAULT = " + SOURCE_DEFAULT_AT + ";\n"
    f'const sourceChoice = document.getElementById("{SOURCE_CHOICE_ID}");\n'
    "function showSource(source) {\n"
    "  sourceChoice.value = source;\n"
    "  for (const [key, ids] of SOURCE_SECTIONS) {\n"
    "    for (const id of ids) {\n"
    "      const section = document.getElementById(id);\n"
    "      if (section !== null) {\n"
    '        section.toggleAttribute("hidden", key !== source);\n'
    "      }\n"
    "    }\n"
    "  }\n"
    "}\n"
    "function restoreSource() {\n"
    '  const recorded = new URLSearchParams(window.location.hash.slice(1)).get("source");\n'
    "  showSource(SOURCE_SECTIONS.has(recorded) ? recorded : SOURCE_DEFAULT);\n"
    "}\n"
    'document.addEventListener("DOMContentLoaded", restoreSource);\n'
    'sourceChoice.addEventListener("change", () => {\n'
    "  const source = SOURCE_SECTIONS.has(sourceChoice.value) ? sourceChoice.value : SOURCE_DEFAULT;\n"
    "  showSource(source);\n"
    '  document.querySelectorAll("input[data-write-confirm]").forEach((box) => {\n'
    "    box.checked = false;\n"
    "  });\n"
    "  recordAddress({ source });\n"
    "});\n"
    "</script>\n"
)
ADDRESS_FIELDS = ("name", "address", "environment", "openapiPath")
ADDRESS_OPTIONAL = ("openapiPath",)
ADDRESS_NOTE_ID = "portdeck-add-address-note"
ADDRESS_ADD_SECTION = (
    f'<section id="{ADDRESS_ADD_ID}">\n'
    + "<h2>add a service at an address</h2>\n"
    + "".join(
        f'<label>{ADDRESS_FIELD_LABELS[k]}{"" if k in ADDRESS_OPTIONAL else REQUIRED_MARK} '
        f'<input data-field="{k}" data-label="{ADDRESS_FIELD_LABELS[k]}" type="text"'
        f'{"" if k in ADDRESS_OPTIONAL else " " + REQUIRED_MARKUP}></label>\n'
        for k in ADDRESS_FIELDS
    )
    + _access_markup(ADDRESS_ADD_ID)
    + f'<button type="button" id="{ADDRESS_ADD_ID}-preview">preview</button>\n'
    + f'<pre id="{ADDRESS_ADD_ID}-entry"></pre>\n'
    + f'<p id="{ADDRESS_NOTE_ID}">{ADD_ENABLE_NOTE}</p>\n'
    + f'<button type="button" aria-describedby="{ADDRESS_NOTE_ID}" '
    f'id="{ADDRESS_ADD_ID}-confirm" disabled>add</button>\n'
    + f'<p id="{ADDRESS_ADD_ID}-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    + "</section>\n"
)
ADDRESS_ADD_SCRIPT = (
    '<script id="portdeck-add-address-script">\n'
    "const ADDRESS_SCHEME_PORTS = new Map(Object.entries("
    + json.dumps({f"{k}:": v for k, v in ADDRESS_SCHEMES.items()}) + "));\n"
    'const addressInputs = document.querySelectorAll("#portdeck-add-address input[data-field]");\n'
    'const addressEntry = document.getElementById("portdeck-add-address-entry");\n'
    'const addressConfirm = document.getElementById("portdeck-add-address-confirm");\n'
    'const addressAnswer = document.getElementById("portdeck-add-address-answer");\n'
    "const addressAccess = " + _access_js(ADDRESS_ADD_ID) + ";\n"
    "let addressPreviewed = null;\n"
    "function addressReset() {\n"
    "  addressPreviewed = null;\n"
    "  addressConfirm.disabled = true;\n"
    '  addressEntry.textContent = "";\n'
    "}\n"
    "function addressHostPort(address) {\n"
    "  const url = new URL(address);\n"
    '  const port = url.port !== "" ? url.port : String(ADDRESS_SCHEME_PORTS.get(url.protocol));\n'
    '  return url.hostname + ":" + port;\n'
    "}\n"
    "function addressRow(entry) {\n"
    "  const row = addServiceRow(\n"
    "    { ...entry, noDocument: entry.openapiPath === undefined });\n"
    '  row.dataset.kind = "address";\n'
    "  const first = row.querySelector('td[data-col=\"namespace\"]');\n"
    "  first.textContent = addressHostPort(entry.address);\n"
    '  first.setAttribute("title", entry.address);\n'
    "  return row;\n"
    "}\n"
    "async function addressSend(path, body) {\n"
    '  addressAnswer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    '      path, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      return response;\n"
    "    }\n"
    '    addressAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "  } catch (error) {\n"
    "    addressAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "async function addressPreview() {\n"
    "  addressReset();\n"
    "  const missing = [];\n"
    "  addressInputs.forEach((input) => {\n"
    '    if (input.getAttribute("required") !== null && input.value === "") {\n'
    "      missing.push(input.dataset.label);\n"
    "    }\n"
    "  });\n"
    "  if (missing.length > 0) {\n"
    "    addressAnswer.textContent =\n"
    '      (missing.length === 1 ? ADD_MISSING_ONE : ADD_MISSING_MANY) + missing.join(", ");\n'
    "    return;\n"
    "  }\n"
    "  const entry = {};\n"
    "  addressInputs.forEach((input) => {\n"
    '    if (input.value !== "") {\n'
    "      entry[input.dataset.field] = input.value;\n"
    "    }\n"
    "  });\n"
    "  const refused = addressAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    addressAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const body = { entry };\n"
    "  if (addressAccess.readWrite()) {\n"
    "    entry.readOnly = false;\n"
    "    body.confirmWrite = true;\n"
    "  }\n"
    "  const response = await addressSend(ADD_PREVIEW_PATH, body);\n"
    "  if (response !== null) {\n"
    "    const shown = await response.json();\n"
    "    addressPreviewed = { entry, proof: shown.proof };\n"
    "    if (body.confirmWrite === true) {\n"
    "      addressPreviewed.confirmWrite = true;\n"
    "    }\n"
    "    addressEntry.textContent = shown.entry;\n"
    "    addressConfirm.disabled = false;\n"
    "  }\n"
    "}\n"
    "async function addressConfirmed() {\n"
    "  const refused = addressAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    addressAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const sent = addressPreviewed;\n"
    "  addressReset();\n"
    "  if (sent === null) {\n"
    "    return;\n"
    "  }\n"
    "  const response = await addressSend(ADD_CONFIRM_PATH, sent);\n"
    "  if (response !== null) {\n"
    '    addressAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "    if (addressAnswer.textContent === ADD_DONE + sent.entry.name) {\n"
    "      addressRow(sent.entry);\n"
    "    }\n"
    "  }\n"
    "}\n"
    'document.getElementById("portdeck-add-address-preview")\n'
    '  .addEventListener("click", addressPreview);\n'
    'addressConfirm.addEventListener("click", addressConfirmed);\n'
    'addressInputs.forEach((input) => input.addEventListener("input", addressReset));\n'
    'addressInputs.forEach((input) => input.addEventListener("input", addressAccess.clear));\n'
    'addressAccess.choice.addEventListener("change", addressReset);\n'
    "</script>\n"
)

EDIT_ID = "portdeck-edit"
EDIT_LABEL = "edit"
EDIT_HEADING = "edit a service"
EDIT_ENABLE_NOTE = "save becomes available after preview"
EDIT_UNCHANGED = "nothing changed; nothing was sent"
EDIT_DONE = "service saved: "
EDIT_FIELDS = {
    SETTINGS_KIND_KUBERNETES: ("name", "remotePort", "localPort", "openapiPath", "environment"),
    SETTINGS_KIND_ADDRESS: ("name", "address", "openapiPath", "environment"),
}
EDIT_FIELD_LABELS = {
    k: {**FIELD_LABELS, **ADDRESS_FIELD_LABELS}[k]
    for k in dict.fromkeys(
        EDIT_FIELDS[SETTINGS_KIND_KUBERNETES] + EDIT_FIELDS[SETTINGS_KIND_ADDRESS]
    )
}
EDIT_NUMBERS = ("remotePort", "localPort")
EDIT_SETTINGS_OPEN, EDIT_SETTINGS_CLOSE = SETTINGS_ROUTE.split("{service}")
EDIT_AT = CATALOG_EMPTY_ELEMENT + "</section>\n"
EDIT_SECTION = (
    f'<section id="{EDIT_ID}" hidden>\n'
    + f'<h2 id="{EDIT_ID}-heading">{EDIT_HEADING}</h2>\n'
    + f'<div id="{EDIT_ID}-fields"></div>\n'
    + _access_markup(EDIT_ID)
    + f'<button type="button" id="{EDIT_ID}-preview">preview</button>\n'
    + f'<pre id="{EDIT_ID}-entry"></pre>\n'
    + f'<p id="{EDIT_ID}-note">{EDIT_ENABLE_NOTE}</p>\n'
    + f'<button type="button" aria-describedby="{EDIT_ID}-note" id="{EDIT_ID}-save" disabled>'
    "save</button>\n"
    + f'<p id="{EDIT_ID}-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    + "</section>\n"
)
EDIT_SCRIPT = (
    '<script id="portdeck-edit-script">\n'
    "const EDIT_FIELDS = " + json.dumps(EDIT_FIELDS) + ";\n"
    "const EDIT_FIELD_LABELS = " + json.dumps(EDIT_FIELD_LABELS) + ";\n"
    "const EDIT_NUMBERS = " + json.dumps(list(EDIT_NUMBERS)) + ";\n"
    "const EDIT_LABEL = " + json.dumps(EDIT_LABEL) + ";\n"
    "const EDIT_HEADING = " + json.dumps(EDIT_HEADING) + ";\n"
    "const EDIT_UNCHANGED = " + json.dumps(EDIT_UNCHANGED) + ";\n"
    "const EDIT_DONE = " + json.dumps(EDIT_DONE) + ";\n"
    "const EDIT_SAVED_AS = " + json.dumps(EDIT_SAVED_AS) + ";\n"
    "const EDIT_PREVIEW_PATH = " + json.dumps(EDIT_PREVIEW_PATH) + ";\n"
    "const EDIT_APPLY_PATH = " + json.dumps(EDIT_APPLY_PATH) + ";\n"
    "const EDIT_SETTINGS_OPEN = " + json.dumps(EDIT_SETTINGS_OPEN) + ";\n"
    "const EDIT_SETTINGS_CLOSE = " + json.dumps(EDIT_SETTINGS_CLOSE) + ";\n"
    "const EDIT_KIND_ADDRESS = " + json.dumps(SETTINGS_KIND_ADDRESS) + ";\n"
    "const EDIT_READ_ONLY_CHOICE = " + json.dumps(ACCESS_READ_ONLY) + ";\n"
    "const EDIT_READ_WRITE_CHOICE = " + json.dumps(ACCESS_READ_WRITE) + ";\n"
    "const EDIT_READ_ONLY = " + json.dumps(" " + READ_ONLY_MARK) + ";\n"
    "const EDIT_SCHEMES = "
    + json.dumps({f"{k}:": v for k, v in ADDRESS_SCHEMES.items()}) + ";\n"
    f'const editSection = document.getElementById("{EDIT_ID}");\n'
    f'const editHeading = document.getElementById("{EDIT_ID}-heading");\n'
    f'const editFields = document.getElementById("{EDIT_ID}-fields");\n'
    f'const editEntry = document.getElementById("{EDIT_ID}-entry");\n'
    f'const editSave = document.getElementById("{EDIT_ID}-save");\n'
    f'const editAnswer = document.getElementById("{EDIT_ID}-answer");\n'
    f'const editWriteLine = document.getElementById("{EDIT_ID}-write-line");\n'
    "const editAccess = " + _access_js(EDIT_ID) + ";\n"
    "let editOpened = null;\n"
    "let editPreviewed = null;\n"
    "function editReset() {\n"
    "  editPreviewed = null;\n"
    "  editSave.disabled = true;\n"
    '  editEntry.textContent = "";\n'
    "}\n"
    "function editClose() {\n"
    "  editReset();\n"
    "  editOpened = null;\n"
    '  editAnswer.textContent = "";\n'
    "  editFields.replaceChildren();\n"
    '  editSection.toggleAttribute("hidden", true);\n'
    "}\n"
    "function editText(value) {\n"
    '  return value === null || value === undefined ? "" : String(value);\n'
    "}\n"
    "function editDecorate() {\n"
    "  for (const row of catalogRows()) {\n"
    '    const name = catalogCell(row, "service").textContent;\n'
    '    const button = document.createElement("button");\n'
    '    button.type = "button";\n'
    "    button.dataset.edit = name;\n"
    '    button.setAttribute("aria-label", EDIT_LABEL + " " + name);\n'
    "    button.textContent = EDIT_LABEL;\n"
    '    button.addEventListener("click", () => editOpen(row, button.dataset.edit));\n'
    '    catalogCell(row, "environment").append(" ", button);\n'
    "  }\n"
    "}\n"
    "async function editOpen(row, name) {\n"
    "  editReset();\n"
    '  editAnswer.textContent = "";\n'
    "  editOpened = null;\n"
    "  editFields.replaceChildren();\n"
    '  editHeading.textContent = EDIT_HEADING + ": " + name;\n'
    '  editSection.toggleAttribute("hidden", false);\n'
    "  let response;\n"
    "  try {\n"
    "    response = await customFetch(\n"
    "      EDIT_SETTINGS_OPEN + encodeURIComponent(name) + EDIT_SETTINGS_CLOSE);\n"
    "  } catch (error) {\n"
    "    editAnswer.textContent = LOAD_UNREACHABLE;\n"
    "    return;\n"
    "  }\n"
    "  if (!response.ok) {\n"
    '    editAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "    return;\n"
    "  }\n"
    "  const settings = { ...(await response.json()), name };\n"
    "  for (const field of EDIT_FIELDS[settings.kind] ?? []) {\n"
    '    const label = document.createElement("label");\n'
    '    const input = document.createElement("input");\n'
    '    input.type = EDIT_NUMBERS.includes(field) ? "number" : "text";\n'
    "    input.dataset.field = field;\n"
    "    input.value = editText(settings[field]);\n"
    '    input.addEventListener("input", editReset);\n'
    '    label.append(EDIT_FIELD_LABELS[field] + " ", input);\n'
    "    editFields.append(label);\n"
    "  }\n"
    "  editAccess.choice.value =\n"
    "    settings.readOnly === false ? EDIT_READ_WRITE_CHOICE : EDIT_READ_ONLY_CHOICE;\n"
    "  editAccess.clear();\n"
    '  editWriteLine.toggleAttribute("hidden", !editAccess.readWrite());\n'
    "  editOpened = { name, row, settings };\n"
    "}\n"
    "function editValues() {\n"
    "  const values = {};\n"
    '  for (const input of editFields.querySelectorAll("input[data-field]")) {\n'
    "    const field = input.dataset.field;\n"
    "    if (input.value !== editText(editOpened.settings[field])) {\n"
    '      values[field] = input.type === "number" ? Number(input.value) : input.value;\n'
    "    }\n"
    "  }\n"
    "  const readOnly = !editAccess.readWrite();\n"
    "  if (readOnly !== editOpened.settings.readOnly) {\n"
    "    values.readOnly = readOnly;\n"
    "  }\n"
    "  return values;\n"
    "}\n"
    "async function editSend(path, body) {\n"
    '  editAnswer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    '      path, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      return response;\n"
    "    }\n"
    '    editAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "  } catch (error) {\n"
    "    editAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "async function editPreview() {\n"
    "  editReset();\n"
    '  editAnswer.textContent = "";\n'
    "  if (editOpened === null) {\n"
    "    return;\n"
    "  }\n"
    "  const refused = editAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    editAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const values = editValues();\n"
    "  if (Object.keys(values).length === 0) {\n"
    "    editAnswer.textContent = EDIT_UNCHANGED;\n"
    "    return;\n"
    "  }\n"
    "  const body = { name: editOpened.name, values };\n"
    "  if (editAccess.readWrite()) {\n"
    "    body.confirmWrite = true;\n"
    "  }\n"
    "  const response = await editSend(EDIT_PREVIEW_PATH, body);\n"
    "  if (response !== null) {\n"
    "    const shown = await response.json();\n"
    "    editPreviewed = { ...body, proof: shown.proof };\n"
    "    editEntry.textContent = shown.entry;\n"
    "    editSave.disabled = false;\n"
    "  }\n"
    "}\n"
    "function editRow(opened, values, name) {\n"
    "  const settings = { ...opened.settings, ...values };\n"
    "  opened.settings = settings;\n"
    "  if (settings.kind === EDIT_KIND_ADDRESS && values.address !== undefined) {\n"
    '    const first = catalogCell(opened.row, "namespace");\n'
    "    const url = new URL(settings.address);\n"
    '    first.textContent = url.hostname + ":" + (url.port || EDIT_SCHEMES[url.protocol]);\n'
    '    first.setAttribute("title", settings.address);\n'
    "  }\n"
    '  const env = catalogCell(opened.row, "environment");\n'
    '  const button = env.querySelector("button[data-edit]");\n'
    '  const remove = env.querySelector("button[data-remove]");\n'
    '  const panel = env.querySelector("div[data-remove-panel]");\n'
    "  env.replaceChildren(\n"
    "    wordsSpan(\n"
    '      settings.environment + (settings.readOnly === true ? EDIT_READ_ONLY : "")),\n'
    '    " ", button, " ", remove);\n'
    "  if (panel !== null) {\n"
    "    env.append(panel);\n"
    "  }\n"
    "  if (name !== opened.name) {\n"
    "    editRenamed(opened, name, button, remove);\n"
    "  }\n"
    "}\n"
    "function editRenamed(opened, name, button, remove) {\n"
    "  const at = configs.findIndex((c) => c.slug === opened.name);\n"
    "  const [old] = configs.splice(at, 1);\n"
    '  const service = catalogCell(opened.row, "service");\n'
    "  service.textContent = name;\n"
    '  service.setAttribute("title", name);\n'
    "  button.dataset.edit = name;\n"
    '  button.setAttribute("aria-label", EDIT_LABEL + " " + name);\n'
    "  remove.dataset.remove = name;\n"
    '  remove.setAttribute("aria-label", REMOVE_LABEL + " " + name);\n'
    "  remove.disabled = false;\n"
    "  const next = opened.row.nextElementSibling;\n"
    "  if (next !== null && next.dataset.removeRow !== undefined) {\n"
    "    next.remove();\n"
    "  }\n"
    '  if (heldAddress.get("view") === opened.name) {\n'
    "    recordAddress({ view: name });\n"
    "  }\n"
    "  joinRow(opened.row, { ...opened.settings, noDocument: old.noDocument });\n"
    "  configs.splice(at, 0, configs.pop());\n"
    "  opened.name = name;\n"
    "  if (editOpened === opened) {\n"
    '    editHeading.textContent = EDIT_HEADING + ": " + name;\n'
    "  }\n"
    "  refreshCatalog();\n"
    "}\n"
    "async function editSaved() {\n"
    "  const refused = editAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    editAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const sent = editPreviewed;\n"
    "  const opened = editOpened;\n"
    "  editReset();\n"
    "  if (sent === null || opened === null) {\n"
    "    return;\n"
    "  }\n"
    "  const response = await editSend(EDIT_APPLY_PATH, sent);\n"
    "  if (response !== null) {\n"
    "    const saved = await response.json();\n"
    "    editAnswer.textContent = EDIT_DONE + saved.name + EDIT_SAVED_AS + saved.saved;\n"
    '    document.getElementById(REMOVE_NOTICE_ID).textContent = "";\n'
    "    editRow(opened, sent.values, saved.name);\n"
    "  }\n"
    "}\n"
    'document.addEventListener("DOMContentLoaded", editDecorate);\n'
    f'document.getElementById("{EDIT_ID}-preview").addEventListener("click", editPreview);\n'
    'editSave.addEventListener("click", editSaved);\n'
    'editAccess.choice.addEventListener("change", editReset);\n'
    "</script>\n"
)


REMOVE_LABEL = "remove"
REMOVE_CONFIRM_LABEL = "confirm remove "
REMOVE_CANCEL_LABEL = "cancel"
REMOVE_NOTICE_ID = "portdeck-remove-answer"
REMOVE_NOTICE_ELEMENT = f'<p id="{REMOVE_NOTICE_ID}"{ANSWER_LIVE_MARKUP}></p>\n'
REMOVE_DONE = "service removed: "
REMOVE_SAVED_AS = EDIT_SAVED_AS
REMOVE_SCRIPT = (
    '<script id="portdeck-remove-script">\n'
    "const REMOVE_LABEL = " + json.dumps(REMOVE_LABEL) + ";\n"
    "const REMOVE_CONFIRM_LABEL = " + json.dumps(REMOVE_CONFIRM_LABEL) + ";\n"
    "const REMOVE_CANCEL_LABEL = " + json.dumps(REMOVE_CANCEL_LABEL) + ";\n"
    "const REMOVE_PREVIEW_PATH = " + json.dumps(REMOVE_PREVIEW_PATH) + ";\n"
    "const REMOVE_APPLY_PATH = " + json.dumps(REMOVE_APPLY_PATH) + ";\n"
    "const REMOVE_NOTICE_ID = " + json.dumps(REMOVE_NOTICE_ID) + ";\n"
    "const REMOVE_DONE = " + json.dumps(REMOVE_DONE) + ";\n"
    "const REMOVE_SAVED_AS = " + json.dumps(REMOVE_SAVED_AS) + ";\n"
    "function removeDecorate() {\n"
    "  for (const row of catalogRows()) {\n"
    '    const name = catalogCell(row, "service").textContent;\n'
    '    const button = document.createElement("button");\n'
    '    button.type = "button";\n'
    "    button.dataset.remove = name;\n"
    '    button.setAttribute("aria-label", REMOVE_LABEL + " " + name);\n'
    "    button.textContent = REMOVE_LABEL;\n"
    '    button.addEventListener("click", () => removeAsk(row, button.dataset.remove, button));\n'
    '    catalogCell(row, "environment").append(" ", button);\n'
    "  }\n"
    "}\n"
    "async function removeSend(path, body, answer) {\n"
    '  answer.textContent = "";\n'
    "  try {\n"
    "    const response = await customFetch(\n"
    '      path, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      return await response.json();\n"
    "    }\n"
    '    answer.textContent = (await response.text()).split("\\n")[0];\n'
    "  } catch (error) {\n"
    "    answer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "async function removeAsk(row, name, button) {\n"
    "  if (button.disabled) {\n"
    "    return;\n"
    "  }\n"
    "  button.disabled = true;\n"
    '  const panel = document.createElement("div");\n'
    "  panel.dataset.removePanel = name;\n"
    '  const panelRow = document.createElement("tr");\n'
    "  panelRow.dataset.removeRow = name;\n"
    '  const panelCell = document.createElement("td");\n'
    '  panelCell.setAttribute("colspan",\n'
    '    String(document.querySelectorAll("#portdeck-catalog thead th").length));\n'
    "  panelCell.append(panel);\n"
    "  panelRow.append(panelCell);\n"
    '  const answer = document.createElement("span");\n'
    "  answer.dataset.removeAnswer = name;\n"
    + ANSWER_LIVE_SCRIPT +
    '  const cancel = document.createElement("button");\n'
    '  cancel.type = "button";\n'
    "  cancel.dataset.removeCancel = name;\n"
    "  cancel.textContent = REMOVE_CANCEL_LABEL;\n"
    '  cancel.addEventListener("click", () => {\n'
    "    panelRow.remove();\n"
    "    button.disabled = false;\n"
    "  });\n"
    "  const shown = await removeSend(REMOVE_PREVIEW_PATH, { name }, answer);\n"
    "  if (shown !== null) {\n"
    '    const entry = document.createElement("pre");\n'
    "    entry.dataset.removeEntry = name;\n"
    "    entry.textContent = shown.entry;\n"
    '    const confirm = document.createElement("button");\n'
    '    confirm.type = "button";\n'
    "    confirm.dataset.removeConfirm = name;\n"
    "    confirm.textContent = REMOVE_CONFIRM_LABEL + name;\n"
    "    const held = { sent: false, proof: shown.proof };\n"
    '    confirm.addEventListener("click", () => removeConfirmed(row, panelRow, name, held, confirm, answer));\n'
    '    panel.append(entry, confirm, " ");\n'
    "  }\n"
    '  panel.append(cancel, " ", answer);\n'
    "  row.after(panelRow);\n"
    "}\n"
    "async function removeConfirmed(row, panelRow, name, held, confirm, answer) {\n"
    "  if (held.sent) {\n"
    "    return;\n"
    "  }\n"
    "  held.sent = true;\n"
    "  confirm.disabled = true;\n"
    "  const removed = await removeSend(REMOVE_APPLY_PATH, { name, proof: held.proof }, answer);\n"
    "  if (removed === null) {\n"
    "    return;\n"
    "  }\n"
    "  row.remove();\n"
    "  panelRow.remove();\n"
    "  const notice = document.getElementById(REMOVE_NOTICE_ID);\n"
    "  notice.textContent = REMOVE_DONE + removed.name + REMOVE_SAVED_AS + removed.saved;\n"
    '  editAnswer.textContent = "";\n'
    "  if (editOpened !== null && editOpened.name === name) {\n"
    "    editClose();\n"
    "  }\n"
    "  const at = configs.findIndex((c) => c.slug === name);\n"
    "  if (at >= 0) {\n"
    "    configs.splice(at, 1);\n"
    "  }\n"
    "  showCounts();\n"
    "  showCatalogEmpty();\n"
    "  showReference(configs.map((d) => outcomes.get(d.slug) ?? null));\n"
    "}\n"
    'document.addEventListener("DOMContentLoaded", removeDecorate);\n'
    "</script>\n"
)


def _edit_page(page: str) -> str:
    """The page under up with the add switch on: the edit form and its script, then the remove
    script, after the services table; the remove notice line closes the services section; each
    row gains its edit and remove buttons when the page loads."""
    return page.replace(
        EDIT_AT,
        CATALOG_EMPTY_ELEMENT + REMOVE_NOTICE_ELEMENT + "</section>\n"
        + EDIT_SECTION + EDIT_SCRIPT + REMOVE_SCRIPT,
        1,
    )

BATCH_OPEN = '<section id="portdeck-batch">\n'
BATCH_HEADING = "<h2>add selected services</h2>\n"
BATCH_SELECT_ALL_ID = "portdeck-listing-select-all"
BATCH_SELECT_ALL = "select all listed services"
BATCH_HEAD_LABELS = ("service", "pods", "result")
BATCH_ENVIRONMENT = '<label>environment <input id="portdeck-batch-environment" type="text"></label>\n'
BATCH_ACCESS = _access_markup("portdeck-batch")
BATCH_PRESS_ID = "portdeck-batch-press"
BATCH_OPEN_ID = "portdeck-batch-open"
BATCH_OPEN_LABEL = "Open " + TAB_SERVICES_LABEL
BATCH_SECTION = (
    BATCH_OPEN
    + BATCH_HEADING
    + BATCH_ENVIRONMENT
    + BATCH_ACCESS
    + f'<button type="button" id="{BATCH_PRESS_ID}" hidden></button>\n'
    + f'<div id="{BATCH_SUMMARY_ID}">\n'
    + f'<p id="portdeck-batch-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    + '<ul id="portdeck-batch-results"></ul>\n'
    + "</div>\n"
    + f'<button type="button" id="{BATCH_OPEN_ID}" hidden>{BATCH_OPEN_LABEL}</button>\n'
    + "</section>\n"
)
BATCH_SECTION_CHECK = BATCH_SECTION.replace(BATCH_ENVIRONMENT + BATCH_ACCESS, "", 1)
PRESS_ADD_LABEL = "Add {n} selected services"
PRESS_CHECK_LABEL = "Check {n} selected services"
PRESS_OUTCOMES = {"found": "API document found", "no-document": "no API document"}
PRESS_TONES = {"found": "ok", "no-document": "warning", ONE_PRESS_NOT_ADDED: "refused"}
PRESS_ADDED_AS = "; added as "
PRESS_WOULD_ADD = "; would be added as "
PRESS_NOT_ADDED = "not added: "
PRESS_RENAMED = "renamed "
PRESS_RENAMED_TO = " to "
PRESS_NEEDS = "nothing was written: adding services needs {setting} on"
PRESS_NONE_ADDED = "nothing was written: no selected service can be added"
PRESS_PROBING_OFF = f"adding listed services needs {ONE_PRESS_PROBE_SETTING} on"
PRESS_PROBING_OFF_LINE = f'<p id="portdeck-press-off">{PRESS_PROBING_OFF}</p>\n'
PRESS_ADD_AT = "const PRESS_ADDING = true;\nconst PRESS_LABEL = " + json.dumps(PRESS_ADD_LABEL) + ";\n"
PRESS_CHECK_AT = (
    "const PRESS_ADDING = false;\nconst PRESS_LABEL = " + json.dumps(PRESS_CHECK_LABEL) + ";\n"
)
PRESS_SCRIPT = (
    '<script id="portdeck-press-script">\n'
    + PRESS_ADD_AT
    + "const PRESS_PATH = " + json.dumps(ONE_PRESS_PATH) + ";\n"
    "const PRESS_REGISTERED = " + json.dumps(LISTING_REGISTERED) + ";\n"
    "const PRESS_NOT_ADDED_OUTCOME = " + json.dumps(ONE_PRESS_NOT_ADDED) + ";\n"
    "const PRESS_NO_DOCUMENT = " + json.dumps(PROBE_NO_DOCUMENT) + ";\n"
    "const PRESS_BUSY = " + json.dumps(PROBE_BUSY) + ";\n"
    "const PRESS_MISSING = " + json.dumps(ADD_MISSING_ONE + "environment") + ";\n"
    "const PRESS_DONE = " + json.dumps(ADD_DONE_MANY) + ";\n"
    "const PRESS_JOIN_SKIPPED = " + json.dumps(JOIN_SKIPPED) + ";\n"
    "const PRESS_OUTCOMES = " + json.dumps(PRESS_OUTCOMES) + ";\n"
    "const PRESS_ADDED_AS = " + json.dumps(PRESS_ADDED_AS) + ";\n"
    "const PRESS_WOULD_ADD = " + json.dumps(PRESS_WOULD_ADD) + ";\n"
    "const PRESS_NOT_ADDED = " + json.dumps(PRESS_NOT_ADDED) + ";\n"
    "const PRESS_RENAMED = " + json.dumps(PRESS_RENAMED) + ";\n"
    "const PRESS_RENAMED_TO = " + json.dumps(PRESS_RENAMED_TO) + ";\n"
    "const PRESS_NEEDS = " + json.dumps(PRESS_NEEDS) + ";\n"
    "const PRESS_NONE_ADDED = " + json.dumps(PRESS_NONE_ADDED) + ";\n"
    "const PRESS_SELECT_ALL = " + json.dumps(BATCH_SELECT_ALL) + ";\n"
    "const PRESS_SELECT_ONE = " + json.dumps(BATCH_SELECT_ONE) + ";\n"
    "const PRESS_HEAD_LABELS = " + json.dumps(list(BATCH_HEAD_LABELS)) + ";\n"
    "const PRESS_ADDED_MARK = " + json.dumps(PRESS_ADDED_MARK) + ";\n"
    "const PRESS_ADDED_JOIN = " + json.dumps(PRESS_ADDED_JOIN) + ";\n"
    "const PRESS_TONES = " + json.dumps(PRESS_TONES) + ";\n"
    'const pressRows = document.getElementById("portdeck-listing-rows");\n'
    "const pressButton = document.getElementById(" + json.dumps(BATCH_PRESS_ID) + ");\n"
    'const pressAnswer = document.getElementById("portdeck-batch-answer");\n'
    'const pressResults = document.getElementById("portdeck-batch-results");\n'
    'const pressEnvironment = document.getElementById("portdeck-batch-environment");\n'
    "const pressOpen = document.getElementById(" + json.dumps(BATCH_OPEN_ID) + ");\n"
    "const PRESS_SERVICES_TAB = " + json.dumps(TAB_SERVICES_ID) + ";\n"
    "const pressAccess = PRESS_ADDING ? " + _access_js("portdeck-batch") + " : null;\n"
    "if (pressAccess !== null) {\n"
    '  pressEnvironment.addEventListener("input", pressAccess.clear);\n'
    "}\n"
    'const pressSelectAll = document.createElement("input");\n'
    'pressSelectAll.type = "checkbox";\n'
    'pressSelectAll.setAttribute("id", ' + json.dumps(BATCH_SELECT_ALL_ID) + ");\n"
    'pressSelectAll.setAttribute("aria-label", PRESS_SELECT_ALL);\n'
    "function pressBoxes() {\n"
    '  return [...pressRows.querySelectorAll("input[data-select]")];\n'
    "}\n"
    "function pressCount() {\n"
    "  if (pressAccess !== null) {\n"
    "    pressAccess.clear();\n"
    "  }\n"
    "  const boxes = pressBoxes();\n"
    "  const n = boxes.filter((box) => box.checked === true).length;\n"
    '  pressButton.textContent = PRESS_LABEL.replace("{n}", String(n));\n'
    '  pressButton.toggleAttribute("hidden", n === 0);\n'
    "  pressSelectAll.checked = boxes.length > 0 && boxes.every((box) => box.checked === true);\n"
    "}\n"
    'pressSelectAll.addEventListener("click", () => {\n'
    "  pressBoxes().forEach((box) => { box.checked = pressSelectAll.checked === true; });\n"
    "  pressCount();\n"
    "});\n"
    'const pressHead = document.createElement("thead");\n'
    'const pressHeadRow = document.createElement("tr");\n'
    'const pressHeadCell = document.createElement("th");\n'
    'pressHeadCell.setAttribute("scope", "col");\n'
    'pressHeadCell.dataset.col = "select";\n'
    "pressHeadCell.append(pressSelectAll);\n"
    "pressHeadRow.append(pressHeadCell);\n"
    "for (const label of PRESS_HEAD_LABELS) {\n"
    '  const headCell = document.createElement("th");\n'
    '  headCell.setAttribute("scope", "col");\n'
    "  headCell.textContent = label;\n"
    "  pressHeadRow.append(headCell);\n"
    "}\n"
    "pressHead.append(pressHeadRow);\n"
    "pressRows.parentElement.append(pressHead);\n"
    "pressHead.after(pressRows);\n"
    "function selectCell(texts, context, namespace) {\n"
    '  const cell = document.createElement("td");\n'
    '  cell.dataset.col = "select";\n'
    "  if (texts.length === 3 && texts[2] === PRESS_REGISTERED) {\n"
    "    return cell;\n"
    "  }\n"
    '  const box = document.createElement("input");\n'
    '  box.type = "checkbox";\n'
    '  box.dataset.select = "1";\n'
    "  box.dataset.context = context;\n"
    "  box.dataset.namespace = namespace;\n"
    "  box.dataset.service = texts[0];\n"
    '  box.setAttribute("aria-label", PRESS_SELECT_ONE + texts[0]);\n'
    '  box.addEventListener("click", pressCount);\n'
    "  cell.append(box);\n"
    "  return cell;\n"
    "}\n"
    'document.getElementById("portdeck-listing-run").addEventListener("click", pressCount);\n'
    "function pressLine(text, outcome) {\n"
    '  const item = document.createElement("li");\n'
    "  item.textContent = text;\n"
    "  if (Object.hasOwn(PRESS_TONES, outcome)) {\n"
    "    item.dataset.outcome = PRESS_TONES[outcome];\n"
    "  }\n"
    "  pressResults.append(item);\n"
    "}\n"
    "function pressMark(row) {\n"
    '  const mark = document.createElement("span");\n'
    '  mark.dataset.part = "added";\n'
    "  mark.textContent = PRESS_ADDED_MARK;\n"
    '  const forward = catalogCell(row, "forward");\n'
    "  forward.replaceChildren(mark, PRESS_ADDED_JOIN, ...forward.childNodes);\n"
    "}\n"
    "function pressShow(answer) {\n"
    "  for (const result of answer.results) {\n"
    "    if (result.outcome === PRESS_NOT_ADDED_OUTCOME) {\n"
    '      pressLine(result.service + ": " + PRESS_NOT_ADDED + result.reason, result.outcome);\n'
    "    } else {\n"
    '      pressLine(result.service + ": " + PRESS_OUTCOMES[result.outcome]\n'
    "        + (answer.written ? PRESS_ADDED_AS : PRESS_WOULD_ADD) + result.name, result.outcome);\n"
    "    }\n"
    "  }\n"
    "  for (const rename of answer.renames) {\n"
    "    pressLine(PRESS_RENAMED + rename.from + PRESS_RENAMED_TO + rename.to);\n"
    "  }\n"
    "  if (answer.written) {\n"
    "    const named = answer.results.filter((r) => r.name !== null);\n"
    '    pressAnswer.textContent = PRESS_DONE + named.map((r) => r.name).join(", ")\n'
    "      + (answer.next_start.length > 0\n"
    '        ? "; " + PRESS_JOIN_SKIPPED + ": " + answer.next_start.join(", ") : "");\n'
    "    for (const r of named) {\n"
    "      if (!answer.next_start.includes(r.name)) {\n"
    "        const row = addServiceRow(\n"
    "          { namespace: r.namespace, name: r.name, environment: answer.environment,\n"
    "            readOnly: answer.readOnly, noDocument: r.outcome === PRESS_NO_DOCUMENT });\n"
    "        pressMark(row);\n"
    "      }\n"
    "    }\n"
    "    pressBoxes().forEach((box) => { box.checked = false; });\n"
    '    pressOpen.toggleAttribute("hidden", false);\n'
    "    pressCount();\n"
    "  } else if (answer.needs !== null) {\n"
    '    pressAnswer.textContent = PRESS_NEEDS.replace("{setting}", answer.needs);\n'
    "  } else {\n"
    "    pressAnswer.textContent = PRESS_NONE_ADDED;\n"
    "  }\n"
    "}\n"
    "async function pressAdd() {\n"
    "  const selected = pressBoxes().filter((box) => box.checked === true).map((box) =>\n"
    "    ({ context: box.dataset.context, namespace: box.dataset.namespace,\n"
    "      service: box.dataset.service }));\n"
    "  const body = { selected };\n"
    "  if (PRESS_ADDING) {\n"
    '    if (pressEnvironment.value === "") {\n'
    "      pressAnswer.textContent = PRESS_MISSING;\n"
    "      return;\n"
    "    }\n"
    "    const refused = pressAccess.refusal();\n"
    "    if (refused !== null) {\n"
    "      pressAnswer.textContent = refused;\n"
    "      return;\n"
    "    }\n"
    "    if (pressAccess.readWrite()) {\n"
    "      selected.forEach((item) => { item.readOnly = false; });\n"
    "      body.confirmWrite = true;\n"
    "    }\n"
    "    body.environment = pressEnvironment.value;\n"
    '    body.read = pressRows.dataset.read ?? "";\n'
    "  }\n"
    "  pressResults.replaceChildren();\n"
    '  pressOpen.toggleAttribute("hidden", true);\n'
    "  pressAnswer.textContent = PRESS_BUSY;\n"
    "  pressButton.disabled = true;\n"
    "  try {\n"
    "    const response = await customFetch(\n"
    '      PRESS_PATH, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (response.ok) {\n"
    "      pressShow({ ...(await response.json()), environment: body.environment,\n"
    "        readOnly: body.confirmWrite !== true });\n"
    "    } else {\n"
    '      pressAnswer.textContent = (await response.text()).split("\\n")[0];\n'
    "    }\n"
    "  } catch (error) {\n"
    "    pressAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  pressButton.disabled = false;\n"
    "}\n"
    'pressButton.addEventListener("click", pressAdd);\n'
    'pressOpen.addEventListener("click", () =>\n'
    "  chooseTab(document.getElementById(PRESS_SERVICES_TAB)));\n"
    "</script>\n"
)


ADDRESS_LIST_LINES_LABEL = "addresses, one per line"
ADDRESS_LIST_CHECK_LABEL = "check addresses"
ADDRESS_LIST_ADD_LABEL = "Add {n} ticked addresses"
ADDRESS_LIST_EMPTY = "type at least one address; nothing was sent"
ADDRESS_LIST_REGISTERED = "Already added"
ADDRESS_LIST_NAME_LABEL = "name"
ADDRESS_LIST_PHRASES = {
    **{s: PROBE_PHRASES[s] for s in PROBE_STATES},
    ADDRESS_UNTRUSTED: "Certificate is not trusted",
    ADDRESS_INVALID: "Not a valid address",
}
ADDRESS_LIST_SKIPPED = "; " + JOIN_SKIPPED + ": "
ADDRESS_LIST_PORTS_LABEL = "list local ports"
ADDRESS_LIST_PORTS_BUSY = "listing local ports"
ADDRESS_LIST_PORTS_NONE = "no new local port is listening"
ADDRESS_LIST_UNCHECKED = "unchecked"
ADDRESS_LIST_LOCAL = f"http://{LOOPBACK_HOST}:"
ADDRESS_LIST_PORTS_AT = f'<ul id="{ADDRESS_LIST_ID}-rows"></ul>\n'
ADDRESS_LIST_PORTS_ELEMENT = (
    f'<button type="button" id="{ADDRESS_LIST_ID}-ports">{ADDRESS_LIST_PORTS_LABEL}</button>\n'
    + f'<ul id="{ADDRESS_LIST_ID}-local"></ul>\n'
)
ADDRESS_LIST_SECTION = (
    f'<section id="{ADDRESS_LIST_ID}">\n'
    + "<h2>check several addresses</h2>\n"
    + f'<label>{ADDRESS_LIST_LINES_LABEL} <textarea id="{ADDRESS_LIST_ID}-lines" rows="4">'
    "</textarea></label>\n"
    + f'<button type="button" id="{ADDRESS_LIST_ID}-check">{ADDRESS_LIST_CHECK_LABEL}</button>\n'
    + f'<ul id="{ADDRESS_LIST_ID}-rows"></ul>\n'
    + f'<label>environment <input id="{ADDRESS_LIST_ID}-environment" type="text"></label>\n'
    + _access_markup(ADDRESS_LIST_ID)
    + f'<button type="button" id="{ADDRESS_LIST_ID}-add">'
    + ADDRESS_LIST_ADD_LABEL.replace("{n}", "0")
    + "</button>\n"
    + f'<p id="{ADDRESS_LIST_ID}-answer"{ANSWER_LIVE_MARKUP}></p>\n'
    + "</section>\n"
)
ADDRESS_LIST_SCRIPT = (
    '<script id="portdeck-add-address-list-script">\n'
    "const ADDRESS_LIST_CHECK_PATH = " + json.dumps(ADDRESS_CHECK_PATH) + ";\n"
    "const ADDRESS_LIST_ADDABLE = " + json.dumps(sorted(ONE_PRESS_ADDABLE)) + ";\n"
    "const ADDRESS_LIST_FOUND = " + json.dumps(PROBE_FOUND) + ";\n"
    "const ADDRESS_LIST_INVALID = " + json.dumps(ADDRESS_INVALID) + ";\n"
    "const ADDRESS_LIST_PHRASES = " + json.dumps(ADDRESS_LIST_PHRASES) + ";\n"
    "const ADDRESS_LIST_REGISTERED = " + json.dumps(ADDRESS_LIST_REGISTERED) + ";\n"
    "const ADDRESS_LIST_ADD_LABEL = " + json.dumps(ADDRESS_LIST_ADD_LABEL) + ";\n"
    "const ADDRESS_LIST_EMPTY = " + json.dumps(ADDRESS_LIST_EMPTY) + ";\n"
    "const ADDRESS_LIST_MISSING = " + json.dumps(ADD_MISSING_ONE + "environment") + ";\n"
    "const ADDRESS_LIST_BUSY = " + json.dumps(PROBE_BUSY) + ";\n"
    "const ADDRESS_LIST_DONE = " + json.dumps(ADD_DONE_MANY) + ";\n"
    "const ADDRESS_LIST_SKIPPED = " + json.dumps(ADDRESS_LIST_SKIPPED) + ";\n"
    "const ADDRESS_LIST_ADDED_MARK = " + json.dumps(PRESS_ADDED_MARK) + ";\n"
    "const ADDRESS_LIST_ADDED_JOIN = " + json.dumps(PRESS_ADDED_JOIN) + ";\n"
    "const ADDRESS_LIST_SELECT_ONE = " + json.dumps(BATCH_SELECT_ONE) + ";\n"
    "const ADDRESS_LIST_NAME_LABEL = " + json.dumps(ADDRESS_LIST_NAME_LABEL) + ";\n"
    "const ADDRESS_LIST_PORTS_PATH = " + json.dumps(LISTENING_PATH) + ";\n"
    "const ADDRESS_LIST_PORTS_BUSY = " + json.dumps(ADDRESS_LIST_PORTS_BUSY) + ";\n"
    "const ADDRESS_LIST_PORTS_NONE = " + json.dumps(ADDRESS_LIST_PORTS_NONE) + ";\n"
    "const ADDRESS_LIST_UNCHECKED = " + json.dumps(ADDRESS_LIST_UNCHECKED) + ";\n"
    "const ADDRESS_LIST_LOCAL = " + json.dumps(ADDRESS_LIST_LOCAL) + ";\n"
    f'const addressListLines = document.getElementById("{ADDRESS_LIST_ID}-lines");\n'
    f'const addressListRows = document.getElementById("{ADDRESS_LIST_ID}-rows");\n'
    f'const addressListEnvironment = document.getElementById("{ADDRESS_LIST_ID}-environment");\n'
    f'const addressListButton = document.getElementById("{ADDRESS_LIST_ID}-add");\n'
    f'const addressListAnswer = document.getElementById("{ADDRESS_LIST_ID}-answer");\n'
    "const addressListAccess = " + _access_js(ADDRESS_LIST_ID) + ";\n"
    "let addressListHeld = [];\n"
    f'const addressListLocal = document.getElementById("{ADDRESS_LIST_ID}-local");\n'
    "let addressListPicked = [];\n"
    "let addressListRound = 0;\n"
    "function addressListCount() {\n"
    "  const n = addressListHeld.filter((r) => r.box.checked === true).length;\n"
    '  addressListButton.textContent = ADDRESS_LIST_ADD_LABEL.replace("{n}", String(n));\n'
    "  addressListButton.disabled = n === 0;\n"
    "  addressListAccess.clear();\n"
    "}\n"
    "function addressListFirstLine(text) {\n"
    '  return text.split("\\n")[0];\n'
    "}\n"
    "function addressListWords(result) {\n"
    "  if (result.registered === true) {\n"
    "    return ADDRESS_LIST_REGISTERED;\n"
    "  }\n"
    '  const phrase = ADDRESS_LIST_PHRASES[result.state] ?? "";\n'
    "  if (result.state === ADDRESS_LIST_INVALID) {\n"
    '    return phrase + ": " + result.reason;\n'
    "  }\n"
    "  if (result.state === ADDRESS_LIST_FOUND) {\n"
    '    return phrase + " " + result.path;\n'
    "  }\n"
    "  return phrase;\n"
    "}\n"
    "function addressListRow(result, typed) {\n"
    "  const shown = result.address ?? typed;\n"
    '  const item = document.createElement("li");\n'
    "  item.dataset.state = result.state;\n"
    '  const box = document.createElement("input");\n'
    '  box.type = "checkbox";\n'
    '  box.dataset.tick = "1";\n'
    '  box.setAttribute("aria-label", ADDRESS_LIST_SELECT_ONE + shown);\n'
    '  box.addEventListener("click", addressListCount);\n'
    '  const address = document.createElement("span");\n'
    '  address.dataset.part = "address";\n'
    "  address.textContent = shown;\n"
    '  const label = document.createElement("label");\n'
    '  const name = document.createElement("input");\n'
    '  name.type = "text";\n'
    '  name.dataset.part = "name";\n'
    '  name.value = result.name ?? "";\n'
    '  label.append(ADDRESS_LIST_NAME_LABEL + " ", name);\n'
    '  const words = document.createElement("span");\n'
    '  words.dataset.part = "result";\n'
    "  words.textContent = addressListWords(result);\n"
    "  item.append(box, address, label, words);\n"
    "  addressListRows.append(item);\n"
    "  const open = result.registered !== true && ADDRESS_LIST_ADDABLE.includes(result.state);\n"
    "  box.disabled = !open;\n"
    "  name.disabled = !open;\n"
    "  const held = open ? { box, name, address: shown, path: result.path ?? null } : null;\n"
    "  if (held !== null) {\n"
    "    addressListHeld.push(held);\n"
    "  }\n"
    "  return { item, held };\n"
    "}\n"
    "function addressListLocalRow(found) {\n"
    "  const shown = ADDRESS_LIST_LOCAL + String(found.port);\n"
    '  const item = document.createElement("li");\n'
    "  item.dataset.state = ADDRESS_LIST_UNCHECKED;\n"
    "  item.dataset.port = String(found.port);\n"
    '  const box = document.createElement("input");\n'
    '  box.type = "checkbox";\n'
    '  box.dataset.pick = "1";\n'
    '  box.setAttribute("aria-label", ADDRESS_LIST_SELECT_ONE + shown);\n'
    '  const address = document.createElement("span");\n'
    '  address.dataset.part = "address";\n'
    "  address.textContent = shown;\n"
    '  const process = document.createElement("span");\n'
    '  process.dataset.part = "process";\n'
    "  process.textContent = String(found.process);\n"
    '  item.append(box, address, " ", process);\n'
    "  addressListLocal.append(item);\n"
    "  const picked = { port: found.port, box, address: shown, item, row: null, held: null,\n"
    "    seq: 0 };\n"
    "  addressListPicked.push(picked);\n"
    '  box.addEventListener("click", () => addressListPick(picked));\n'
    "}\n"
    "function addressListForget(r) {\n"
    "  r.seq += 1;\n"
    "  if (r.row !== null) {\n"
    "    r.row.remove();\n"
    "  }\n"
    "  addressListHeld = addressListHeld.filter((h) => h !== r.held);\n"
    "  r.row = null;\n"
    "  r.held = null;\n"
    "  r.item.dataset.state = ADDRESS_LIST_UNCHECKED;\n"
    "}\n"
    "function addressListSettle(r, made, result) {\n"
    "  r.row = made.item;\n"
    "  r.held = made.held;\n"
    "  r.item.dataset.state = result.state;\n"
    "  if (made.held !== null) {\n"
    "    made.held.box.checked = true;\n"
    "  } else {\n"
    "    r.box.checked = false;\n"
    "  }\n"
    "}\n"
    "async function addressListPick(r) {\n"
    "  addressListForget(r);\n"
    "  if (r.box.checked !== true) {\n"
    "    addressListCount();\n"
    "    return;\n"
    "  }\n"
    "  const seq = r.seq;\n"
    "  const round = addressListRound;\n"
    "  let result = null;\n"
    "  let line = LOAD_UNREACHABLE;\n"
    "  addressListAnswer.textContent = ADDRESS_LIST_BUSY;\n"
    "  try {\n"
    "    const response = await customFetch(ADDRESS_LIST_CHECK_PATH,\n"
    '      { method: "POST", body: JSON.stringify({ addresses: [r.address] }) });\n'
    "    if (response.ok) {\n"
    "      result = (await response.json()).results[0];\n"
    "    } else {\n"
    "      line = addressListFirstLine(await response.text());\n"
    "    }\n"
    "  } catch (error) {\n"
    "    line = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  if (r.seq !== seq || addressListRound !== round || r.box.checked !== true) {\n"
    "    return;\n"
    "  }\n"
    "  if (result !== null) {\n"
    "    addressListSettle(r, addressListRow(result, r.address), result);\n"
    '    addressListAnswer.textContent = "";\n'
    "  } else {\n"
    "    r.box.checked = false;\n"
    "    addressListAnswer.textContent = line;\n"
    "  }\n"
    "  addressListCount();\n"
    "}\n"
    "async function addressListPorts() {\n"
    "  addressListAnswer.textContent = ADDRESS_LIST_PORTS_BUSY;\n"
    "  try {\n"
    "    const response = await customFetch(ADDRESS_LIST_PORTS_PATH);\n"
    "    if (response.ok) {\n"
    "      const held = new Set(addressListPicked.map((r) => r.port));\n"
    "      let added = 0;\n"
    "      for (const found of await response.json()) {\n"
    "        if (!held.has(found.port)) {\n"
    "          held.add(found.port);\n"
    "          addressListLocalRow(found);\n"
    "          added += 1;\n"
    "        }\n"
    "      }\n"
    '      addressListAnswer.textContent = added === 0 ? ADDRESS_LIST_PORTS_NONE : "";\n'
    "    } else {\n"
    "      addressListAnswer.textContent = addressListFirstLine(await response.text());\n"
    "    }\n"
    "  } catch (error) {\n"
    "    addressListAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "}\n"
    "async function addressListCheck() {\n"
    '  const typed = addressListLines.value.split("\\n").map((line) => line.trim())\n'
    '    .filter((line) => line !== "");\n'
    "  const picked = addressListPicked.filter((r) => r.box.checked === true);\n"
    "  picked.filter((r) => !typed.includes(r.address)).forEach((r) => typed.push(r.address));\n"
    "  addressListRound += 1;\n"
    "  addressListPicked.forEach((r) => {\n"
    "    r.row = null;\n"
    "    r.held = null;\n"
    "  });\n"
    "  addressListRows.replaceChildren();\n"
    "  addressListHeld = [];\n"
    "  addressListCount();\n"
    "  if (typed.length === 0) {\n"
    "    addressListAnswer.textContent = ADDRESS_LIST_EMPTY;\n"
    "    addressListCount();\n"
    "    return;\n"
    "  }\n"
    "  addressListAnswer.textContent = ADDRESS_LIST_BUSY;\n"
    "  try {\n"
    "    const response = await customFetch(ADDRESS_LIST_CHECK_PATH,\n"
    '      { method: "POST", body: JSON.stringify({ addresses: typed }) });\n'
    "    if (response.ok) {\n"
    "      const answer = await response.json();\n"
    "      answer.results.forEach((result, i) => {\n"
    "        const made = addressListRow(result, typed[i]);\n"
    "        const r = picked.find((p) => p.address === typed[i]);\n"
    "        if (r !== undefined) {\n"
    "          addressListSettle(r, made, result);\n"
    "        }\n"
    "      });\n"
    '      addressListAnswer.textContent = "";\n'
    "    } else {\n"
    "      addressListAnswer.textContent = addressListFirstLine(await response.text());\n"
    "    }\n"
    "  } catch (error) {\n"
    "    addressListAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "  addressListCount();\n"
    "}\n"
    "function addressListMark(row) {\n"
    '  const mark = document.createElement("span");\n'
    '  mark.dataset.part = "added";\n'
    "  mark.textContent = ADDRESS_LIST_ADDED_MARK;\n"
    '  const forward = catalogCell(row, "forward");\n'
    "  forward.replaceChildren(mark, ADDRESS_LIST_ADDED_JOIN, ...forward.childNodes);\n"
    "}\n"
    "async function addressListAdd() {\n"
    "  const ticked = addressListHeld.filter((r) => r.box.checked === true);\n"
    "  if (ticked.length === 0) {\n"
    "    return;\n"
    "  }\n"
    "  const environment = addressListEnvironment.value;\n"
    '  if (environment === "") {\n'
    "    addressListAnswer.textContent = ADDRESS_LIST_MISSING;\n"
    "    return;\n"
    "  }\n"
    "  const refused = addressListAccess.refusal();\n"
    "  if (refused !== null) {\n"
    "    addressListAnswer.textContent = refused;\n"
    "    return;\n"
    "  }\n"
    "  const readWrite = addressListAccess.readWrite();\n"
    "  const entries = ticked.map((r) => {\n"
    "    const entry = { name: r.name.value, address: r.address, environment };\n"
    "    if (r.path !== null) {\n"
    "      entry.openapiPath = r.path;\n"
    "    }\n"
    "    if (readWrite) {\n"
    "      entry.readOnly = false;\n"
    "    }\n"
    "    return entry;\n"
    "  });\n"
    "  const body = { entries };\n"
    "  if (readWrite) {\n"
    "    body.confirmWrite = true;\n"
    "  }\n"
    "  addressListAnswer.textContent = ADDRESS_LIST_BUSY;\n"
    "  try {\n"
    "    const shown = await customFetch(\n"
    '      ADD_PREVIEW_PATH, { method: "POST", body: JSON.stringify(body) });\n'
    "    if (!shown.ok) {\n"
    "      addressListAnswer.textContent = addressListFirstLine(await shown.text());\n"
    "      return;\n"
    "    }\n"
    "    const proof = (await shown.json()).proof;\n"
    "    const added = await customFetch(\n"
    '      ADD_CONFIRM_PATH, { method: "POST", body: JSON.stringify({ ...body, proof }) });\n'
    "    const line = addressListFirstLine(await added.text());\n"
    "    addressListAnswer.textContent = line;\n"
    "    if (!added.ok) {\n"
    "      return;\n"
    "    }\n"
    '    const done = ADDRESS_LIST_DONE + entries.map((e) => e.name).join(", ");\n'
    "    const skipped = line.startsWith(done + ADDRESS_LIST_SKIPPED)\n"
    '      ? line.slice((done + ADDRESS_LIST_SKIPPED).length).split(", ") : [];\n'
    "    for (const entry of entries) {\n"
    "      if (!skipped.includes(entry.name)) {\n"
    "        addressListMark(addressRow({ ...entry }));\n"
    "      }\n"
    "    }\n"
    "    addressListHeld.forEach((r) => { r.box.checked = false; });\n"
    "    addressListCount();\n"
    "  } catch (error) {\n"
    "    addressListAnswer.textContent = LOAD_UNREACHABLE;\n"
    "  }\n"
    "}\n"
    f'document.getElementById("{ADDRESS_LIST_ID}-check")\n'
    '  .addEventListener("click", addressListCheck);\n'
    'addressListButton.addEventListener("click", addressListAdd);\n'
    f'document.getElementById("{ADDRESS_LIST_ID}-ports")\n'
    '  ?.addEventListener("click", addressListPorts);\n'
    'addressListEnvironment.addEventListener("input", addressListAccess.clear);\n'
    "addressListCount();\n"
    "</script>\n"
)


def _gate(page: str) -> str:
    """The page under `up`: the first forward-state read and each poll read are time-limited, no
    document is requested before a state is read, and a document whose forward leaves running is
    dropped, a load still in flight for it discarded, until a later change to running loads it.
    It alone defines joinRow, which makes a row added from the page a live row.
    Its footer names portdeck up."""
    return (
        page.replace(GATE_LOAD_AT, GATE_LOAD, 1)
        .replace(GATE_POLL_AT, GATE_POLL, 1)
        .replace(GATE_START_AT, GATE_START + JOIN_ROW, 1)
        .replace(DROP_LOAD_AT, DROP_LOAD, 1)
        .replace(DROP_SHOW_AT, DROP_SHOW + DROP_SHOW_AT, 1)
        .replace(DROP_LEFT_AT, DROP_LEFT_AT + DROP_LEFT, 1)
        .replace(DROP_DOCUMENT_AT, DROP_DOCUMENT_AT + DROP_DOCUMENT, 1)
        .replace(FOOTER_SERVE, FOOTER_UP, 1)
    )


def _refused_rows(page: str) -> str:
    """The gated page with refusal on: a not-running row shows its forward state, no load again."""
    return page.replace(REFUSED_ROW_AT, REFUSED_ROW_AT + REFUSED_ROW, 1)


def _read_only_suffix(service: Service) -> str:
    """The read-only mark, with its leading space, for a service the proxy refuses writes to;
    else ''."""
    return f" {READ_ONLY_MARK}" if service.read_only else ""


def _no_document(service: Service) -> bool:
    """True when the service names neither openapiPath nor openapiFile: it has no API document."""
    return service.openapi_path is None and service.openapi_file is None


def _catalog_part(part: str, text: str) -> str:
    """One named value inside a merged catalog cell; text is already escaped."""
    return f'<span data-part="{part}">{text}</span>'


def _words(text: str) -> str:
    """A value built word by word: each word stays whole, is cut with an ellipsis when too long,
    and has the full text as hover title. The script's wordsSpan builds it the same way."""
    words = " ".join(
        f'<span class="portdeck-word">{html.escape(word)}</span>' for word in text.split(" ")
    )
    return f'<span title="{html.escape(text)}">{words}</span>'


def _forward_cell(current) -> str:
    """One row's forward cell on first paint: the plain phrase for a read state, with the raw
    state word as its hover title; the blank mark when no state was read. The reason span after
    it starts blank."""
    reason = _catalog_part("reason", CATALOG_BLANK)
    if current is None:
        blank = _catalog_part("state", CATALOG_BLANK)
        return '<td data-col="forward">' + blank + " " + reason + "</td>"
    state = current.state
    phrase = FORWARD_PHRASES.get(state, state)
    return (
        f'<td data-col="forward" title="{html.escape(state)}">'
        + _catalog_part("state", html.escape(phrase))
        + " "
        + reason
        + "</td>"
    )


def _control_cell(service: Service, current) -> str:
    """One row's forward control: its state marker, then stop while its forward is live, start
    otherwise."""
    running = current is not None and current.state in CONTROL_RUNNING
    action = "stop" if running else "start"
    word = FORWARD_MARK_ON if running else FORWARD_MARK_OFF
    hook = FORWARD_HOOK_ON if running else FORWARD_HOOK_OFF
    return (
        f'<td data-col="action"><span data-forward-state="{hook}">{word}</span> '
        f'<button type="button" data-service="{html.escape(service.name)}" '
        f'data-action="{action}" aria-label="{action} {html.escape(service.name)}">'
        f"{action}</button> "
        f'<span class="portdeck-forward-answer"{ANSWER_LIVE_MARKUP}></span></td>'
    )


def _host_port(address: str) -> str:
    """An address's host:port, the scheme's default port when none is given; an IPv6 host in
    brackets. Resolves no name."""
    parts = urlsplit(address)
    port = parts.port if parts.port is not None else ADDRESS_SCHEMES[parts.scheme]
    host = parts.hostname
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _address_forward_cell(current) -> str:
    """An address row's forward cell on first paint: its ADDRESS_PHRASES phrase with the raw
    state as hover title; the blank cell for no state or any other state."""
    if current is None or current.state not in ADDRESS_PHRASES:
        return _forward_cell(None)
    return (
        f'<td data-col="forward" title="{html.escape(current.state)}">'
        + _catalog_part("state", html.escape(ADDRESS_PHRASES[current.state]))
        + " " + _catalog_part("reason", CATALOG_BLANK) + "</td>"
    )


def _catalog_row(service: Service, live: Mapping | None) -> str:
    """One catalog row. An address service's row is marked data-kind=address: its namespace
    cell shows host:port with the full address as title, its forward cell only an address
    phrase, and its action cell no control."""
    s = service
    current = None if live is None else live.get(s.name)
    middle = (
        f'<td data-col="service" title="{html.escape(s.name)}">{html.escape(s.name)}</td>'
        + f'<td data-col="environment">{_words(s.environment + _read_only_suffix(s))}</td>'
    )
    document = (
        '<td data-col="document">'
        + _catalog_part("outcome", NO_DOCUMENT_MARK if _no_document(s) else CATALOG_BLANK) + " "
        + _catalog_part("count", CATALOG_BLANK) + "</td>"
    )
    if s.address is None:
        return (
            f'<tr><td data-col="namespace" title="{html.escape(s.namespace)}">'
            f"{html.escape(s.namespace)}</td>"
            + middle + _forward_cell(current) + document
            + ("" if live is None else _control_cell(s, current))
            + "</tr>\n"
        )
    return (
        f'<tr data-kind="address"><td data-col="namespace" title="{html.escape(s.address)}">'
        f"{html.escape(_host_port(s.address))}</td>"
        + middle + _address_forward_cell(current) + document
        + ("" if live is None else '<td data-col="action"></td>')
        + "</tr>\n"
    )


def _listing_section(contexts: tuple[str, ...]) -> str:
    """The service listing view: one escaped choice per allowed context and a namespace input."""
    options = "".join(
        f'<option value="{html.escape(c)}">{html.escape(c)}</option>' for c in contexts
    )
    return (
        LISTING_OPEN
        + LISTING_HEADING
        + f'<label>{FIELD_LABELS["context"]}{REQUIRED_MARK} '
        f'<select id="portdeck-listing-context" {REQUIRED_MARKUP}>{options}</select></label>\n'
        + f'<label>{FIELD_LABELS["namespace"]}{REQUIRED_MARK} '
        f'<input id="portdeck-listing-namespace" type="text" {REQUIRED_MARKUP}></label>\n'
        + '<button type="button" id="portdeck-listing-run">list</button>\n'
        + f'<p id="portdeck-listing-answer"{ANSWER_LIVE_MARKUP}></p>\n'
        + f'<p id="{LISTING_COUNT_ID}"></p>\n'
        + '<table><tbody id="portdeck-listing-rows"></tbody></table>\n'
        + "</section>\n"
    )


def _rail(count: int) -> str:
    """The left rail: its icon hide/show button, the page's one h1, the two tabs with the
    services count, then the footer naming the mode and the address."""
    return (
        '<div id="portdeck-rail">\n'
        f'<button type="button" id="{RAIL_TOGGLE_ID}" aria-expanded="true" '
        f'aria-controls="{RAIL_BODY_ID}" aria-label="{RAIL_HIDE}">{RAIL_ICON}</button>\n'
        + RAIL_HEADING
        + f'<div id="{RAIL_BODY_ID}">\n'
        f'<div role="tablist" aria-label="{RAIL_LABEL}" aria-orientation="vertical">\n'
        f'<button type="button" role="tab" id="{TAB_SERVICES_ID}" aria-selected="true" '
        f'aria-controls="{PANEL_SERVICES_ID}" tabindex="0">'
        f'{TAB_SERVICES_LABEL} <span class="{TAB_COUNT_CLASS}">{count}</span></button>\n'
        f'<button type="button" role="tab" id="{TAB_DISCOVERY_ID}" aria-selected="false" '
        f'aria-controls="{PANEL_DISCOVERY_ID}" tabindex="-1">{TAB_DISCOVERY_LABEL}</button>\n'
        "</div>\n" + FOOTER_ELEMENT + "</div>\n</div>\n"
    )


def _page(
    token: str,
    services: tuple[Service, ...],
    own_host: str,
    live: Mapping | None = None,
    listing: tuple[str, ...] = (),
    add: bool = False,
    probe: bool = False,
    gated: bool = False,
    refusing: bool = False,
    *, end_leftovers: bool, namespaces: bool = False, local_ports: bool = False,
    contexts: bool = False,
) -> str:
    """The root page: the pinned Scalar build and one configuration per service, in registry order,
    and the read-only catalog rows. With live given, each row also carries its forward control.
    With listing non-empty, the listing view for those contexts follows, after every substitution.
    With add on, the add-service form follows last. With add on, the edit form follows the
    services table and each row gains an edit button. With probe on as well as listing, each
    unregistered listed row carries a checkbox and one button presses the one-press add; with
    listing on and probe off, a line names the probing setting.
    With namespaces on as well as listing, choosing a context fills the namespace input's choices.
    With gated and refusing both on, a not-running row shows its forward state, not load again.
    While end_leftovers is off, the port-taken summary line also names PORTDECK_UP_END_LEFTOVERS.
    With local_ports on as well as add, the several-address section also carries the list local
    ports button.
    With contexts on, the listing view is served whatever listing holds, after the section that
    lists this machine's contexts and adds one to the allow list."""
    served = bool(listing) or contexts
    configs = [
        {
            "title": f"{s.name} ({s.environment})" + _read_only_suffix(s),
            "slug": s.name,
            "url": f"http://{own_host}/spec/{quote(s.name, safe='')}",
            "servers": [{"url": f"http://{own_host}/proxy/{quote(s.name, safe='')}"}],
            **VIEWER_OPTIONS,
            **({"noDocument": True} if _no_document(s) else {}),
            **({"address": True} if s.address is not None else {}),
        }
        for s in services
    ]
    config = (
        json.dumps(configs).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    press = probe and served
    template = PAGE
    if live is not None:
        template = (
            PAGE.replace(CATALOG_HEAD, CONTROL_HEAD, 1)
            .replace(CONTROL_FOLLOW_AT, CONTROL_FOLLOW_AT + CONTROL_FOLLOW, 1)
            .replace(START_ALL_AT, START_ALL_ELEMENT + START_ALL_AT, 1)
            + CONTROL_SCRIPT
            + START_ALL_SCRIPT
        )
    template = (
        template.replace(RAIL_AT, _rail(len(services)), 1) + DISCOVERY_PANEL_OPEN + DISCOVERY_HEAD
    )
    if gated:
        template = _gate(template)
    if gated and refusing:
        template = _refused_rows(template)
    template = template.replace(
        "__PORT_TAKEN_HINT__", json.dumps("" if end_leftovers else PORT_TAKEN_HINT), 1
    )
    template = template.replace("__SUMMARY__", SUMMARY_SERVICES + str(len(services)), 1)
    template = template.replace(FOOTER_ADDRESS_AT, html.escape(own_host), 1)
    if add or served:
        template = template.replace(EMPTY_CARD_ELEMENT, EMPTY_CARD_FIND_ELEMENT, 1)
    catalog = "".join(_catalog_row(s, live) for s in services)
    page = (
        template.replace("__TOKEN__", token)
        .replace("__CONFIG__", config)
        .replace("__CATALOG__", catalog, 1)
    )
    if served:
        script = LISTING_SCRIPT
        if probe:
            script = LISTING_SCRIPT.replace(
                LISTING_ROW_START, LISTING_ROW_START + LISTING_SELECT_CELL, 1
            ).replace(LISTING_READ_AT, LISTING_READ_AT + LISTING_READ, 1)
        page += (
            (CONTEXTS_SECTION if contexts else "")
            + _listing_section(listing)
            + ("" if probe else PRESS_PROBING_OFF_LINE)
            + script
            + (NAMESPACES_SCRIPT if namespaces else "")
            + (CONTEXTS_SCRIPT if contexts else "")
        )
    if press:
        page += (BATCH_SECTION if add else BATCH_SECTION_CHECK) + (
            PRESS_SCRIPT if add else PRESS_SCRIPT.replace(PRESS_ADD_AT, PRESS_CHECK_AT, 1)
        )
    if add:
        section = ADD_SECTION if served else ADD_SECTION_OPEN
        page = _edit_page(_source_page(page + section + ADD_SCRIPT, served, local_ports))
    if not served and not add:
        page += DISCOVERY_EMPTY_LINE
    return page


def _source_page(page: str, listing: bool, local_ports: bool = False) -> str:
    """The page with the Discovery source choice: the rail script's address keys gain source,
    the choice follows the Discovery introduction line, and the address form, its script, then
    the several-address check section and its script, and the choice's script follow last. With nothing recorded the choice opens on Kubernetes
    cluster while the listing is served and on Address (URL) while it is not."""
    default = SOURCE_KUBERNETES if listing else SOURCE_ADDRESS
    section = ADDRESS_LIST_SECTION
    if local_ports:
        section = section.replace(
            ADDRESS_LIST_PORTS_AT, ADDRESS_LIST_PORTS_ELEMENT + ADDRESS_LIST_PORTS_AT, 1
        )
    return (
        page.replace(ADDRESS_KEYS_AT, ADDRESS_KEYS_SOURCE, 1)
        .replace(DISCOVERY_HEAD, DISCOVERY_HEAD + SOURCE_SECTION, 1)
        + ADDRESS_ADD_SECTION
        + ADDRESS_ADD_SCRIPT
        + section
        + ADDRESS_LIST_SCRIPT
        + SOURCE_SCRIPT.replace(SOURCE_DEFAULT_AT, json.dumps(default), 1)
    )
