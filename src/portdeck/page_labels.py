"""The dashboard page's shared labels: the words more than one part of the page uses, and the element
ids, classes and state hooks its styles share with its markup."""

CATALOG_EMPTY_ID = "portdeck-catalog-empty"
VIEWER_EMPTY_ID = "portdeck-viewer-empty"
VIEWER_HEADING_ID = "portdeck-viewer-heading"
EMPTY_CARD_ID = "portdeck-empty-card"
LOAD_UNREACHABLE = "portdeck did not answer"
ANSWER_LIVE = (("role", "status"), ("aria-live", "polite"))
CATALOG_BLANK = "-"
FORWARD_HOOK_ON = "forwarding"
FORWARD_HOOK_OFF = "not-forwarding"
JOIN_SKIPPED = "served from the next start"
BANNER_CLASS = "portdeck-banner"
SUMMARY_ID = "portdeck-summary"
SERVICES_HEAD_ID = "portdeck-services-head"
TOOLBAR_ID = "portdeck-services-toolbar"
RAIL_TOGGLE_ID = "portdeck-rail-toggle"
RAIL_BODY_ID = "portdeck-rail-body"
TAB_SERVICES_LABEL = "portdeck services"
TAB_DISCOVERY_LABEL = "Discovery"
TAB_COUNT_CLASS = "portdeck-tab-count"
DISCOVERY_INTRO_ID = "portdeck-discovery-intro"
DISCOVERY_HEADING_ID = "portdeck-discovery-heading"
DISCOVERY_EMPTY_ID = "portdeck-discovery-empty"
BATCH_SUMMARY_ID = "portdeck-batch-summary"
HISTORY_LABEL = "recent calls"
FREE_LABEL = "free-form request"
LISTING_REGISTERED = "registered"
PROBE_BUSY = "probing"
ADD_DONE = "service added: "
ADD_DONE_MANY = "services added: "
ADD_MISSING_ONE = "missing required field: "
ADD_MISSING_MANY = "missing required fields: "
FIELD_LABELS = {
    "name": "service name",
    "context": "Kubernetes context",
    "namespace": "Kubernetes namespace",
    "target": "target resource",
    "remotePort": "remote port",
    "localPort": "local port",
    "openapiPath": "API document path",
    "environment": "environment label",
}
REQUIRED_MARK = " (required)"
ADD_ENABLE_NOTE = "add becomes available after preview"
ADDRESS_FIELD_LABELS = {
    "name": FIELD_LABELS["name"],
    "address": "address",
    "environment": FIELD_LABELS["environment"],
    "openapiPath": FIELD_LABELS["openapiPath"],
}
EDIT_SAVED_AS = "; earlier file kept as "
BATCH_SELECT_ONE = "select "
PRESS_ADDED_MARK = "added just now"
PRESS_ADDED_JOIN = "; "
