"""The dashboard page's styles: every CSS rule the page serves, joined into PAGE_STYLE."""

from portdeck.page_labels import (
    ANSWER_LIVE,
    BANNER_CLASS,
    BATCH_SUMMARY_ID,
    CATALOG_EMPTY_ID,
    DISCOVERY_EMPTY_ID,
    DISCOVERY_HEADING_ID,
    DISCOVERY_INTRO_ID,
    EMPTY_CARD_ID,
    FORWARD_HOOK_OFF,
    FORWARD_HOOK_ON,
    RAIL_BODY_ID,
    RAIL_TOGGLE_ID,
    SERVICES_HEAD_ID,
    SUMMARY_ID,
    TAB_COUNT_CLASS,
    TOOLBAR_ID,
    VIEWER_EMPTY_ID,
    VIEWER_HEADING_ID,
)

EMPTY_CARD_STYLE = (
    f"#portdeck-catalog #{EMPTY_CARD_ID} {{ text-align: center; padding: 2em 1em; }}\n"
    f"#portdeck-catalog #{EMPTY_CARD_ID} button {{ font-weight: bold; padding: 0.5em 1em; "
    "color: var(--portdeck-text); background-color: var(--portdeck-accent-fill); "
    "border-color: var(--portdeck-accent); }\n"
    f"#portdeck-catalog table[hidden], #portdeck-catalog #{EMPTY_CARD_ID}[hidden] "
    "{ display: none; }\n"
)
TOOLBAR_STYLE = (
    f"#portdeck-catalog #{TOOLBAR_ID} {{ display: flex; flex-wrap: wrap; align-items: center; "
    "gap: 0.5em 1em; "
    "margin-bottom: 0.5em; }\n"
    f"#portdeck-catalog .{BANNER_CLASS} {{ margin: 0 0 0.75em; padding: 0.5em 0.75em; "
    "border-width: 1px; "
    "border-style: solid; border-radius: 8px; }\n"
    f"#portdeck-catalog .{BANNER_CLASS}:empty {{ display: none; }}\n"
)
SERVICES_HEAD_STYLE = (
    f"#portdeck-catalog #{SERVICES_HEAD_ID} {{ display: flex; flex-wrap: wrap; "
    "align-items: baseline; gap: 0 0.75em; }\n"
    f"#portdeck-catalog #{SUMMARY_ID} {{ color: var(--portdeck-muted); }}\n"
)
RAIL_CLOSED = f'#portdeck-rail:has(> #{RAIL_TOGGLE_ID}[aria-expanded="false"])'
SHELL_CLOSED = f'#portdeck-shell:has(#{RAIL_TOGGLE_ID}[aria-expanded="false"])'
RAIL_NARROW = (
    "  #portdeck-shell { padding: 1em; }\n"
    f"  {SHELL_CLOSED} {{ padding: 1em; }}\n"
    "  #portdeck-rail { position: static; width: 100%; height: auto; overflow-y: visible; "
    "border-width: 0 0 1px 0; }\n"
    f"  {RAIL_CLOSED} {{ width: 100%; }}\n"
    '  #portdeck-rail [role="tablist"] { display: flex; flex-direction: row; flex-wrap: wrap; '
    "gap: 0.25em; }\n"
    '  #portdeck-rail [role="tab"] { width: auto; border-width: 0 0 3px 0; }\n'
    '  #portdeck-rail button[aria-selected="true"] { '
    "border-bottom-color: var(--portdeck-accent); }\n"
)
RAIL_STYLE = (
    "#portdeck-shell { display: flex; flex-wrap: wrap; align-items: flex-start; "
    "align-content: flex-start; gap: 1em; position: absolute; top: 0; left: 0; width: 100%; "
    "min-height: 100vh; box-sizing: border-box; padding: 1em 1em 1em calc(13.5rem + 1em); }\n"
    f"{SHELL_CLOSED} {{ padding: 1em 1em 1em calc(3rem + 1em); }}\n"
    "#portdeck-shell > .portdeck-panel { flex: 1 1 20em; min-width: 0; }\n"
    "#portdeck-rail { position: fixed; top: 0; bottom: 0; left: 0; z-index: 1; width: 13.5rem; "
    "height: 100vh; box-sizing: border-box; overflow-y: auto; padding: 0.75em 0.25em; "
    "border-width: 0 1px 0 0; border-style: solid; }\n"
    f"{RAIL_CLOSED} {{ width: 3rem; }}\n"
    f"{RAIL_CLOSED} > #{RAIL_BODY_ID} {{ display: none; }}\n"
    f"{RAIL_CLOSED} > h1 {{ position: absolute; width: 1px; height: 1px; margin: 0; "
    "overflow: hidden; clip-path: inset(50%); white-space: nowrap; }\n"
    "#portdeck-rail > h1 { display: inline-block; vertical-align: middle; margin: 0 0 0 0.5rem; "
    "font-size: 1.05rem; font-weight: 650; }\n"
    "#portdeck-rail button { font: inherit; padding: 0.25em 0.5em; margin: 0.25em 0; "
    "border-width: 1px; border-style: solid; border-radius: 6px; }\n"
    '#portdeck-rail [role="tab"] { display: block; width: 100%; box-sizing: border-box; '
    "text-align: left; padding: 0.4em 0.75em; color: var(--portdeck-muted); "
    "background-color: transparent; border-width: 0 0 0 3px; border-style: solid; "
    "border-color: transparent; border-radius: 0; }\n"
    '#portdeck-rail button[aria-selected="true"] { font-weight: bold; '
    "color: var(--portdeck-text); background-color: var(--portdeck-accent-fill); "
    "border-left-color: var(--portdeck-accent); }\n"
    "#portdeck-rail footer { margin-top: 1em; padding: 0 0.5em; font-size: 0.8em; "
    "color: var(--portdeck-muted); }\n"
    f"#portdeck-rail .{TAB_COUNT_CLASS} {{ display: inline-block; min-width: 1.25em; "
    "padding: 0 0.45em; border-width: 1px; border-style: solid; "
    "border-color: var(--portdeck-border); border-radius: 999px; "
    "background-color: var(--portdeck-surface); font-size: 0.85em; text-align: center; }\n"
)
NARROW_OPEN = "@media (max-width: 600px) {\n"
WIDE_OPEN = "@media not all and " + NARROW_OPEN.removeprefix("@media ")
RAIL_WIDE = (
    "  #portdeck-rail { display: grid; grid-template-columns: auto 1fr; "
    "grid-template-rows: auto 1fr; align-items: center; }\n"
    f"  #portdeck-rail > #{RAIL_BODY_ID} {{ grid-column: 1 / -1; align-self: stretch; "
    "display: flex; flex-direction: column; gap: 1em; }\n"
    "  #portdeck-rail footer { margin-top: auto; }\n"
)
FONT_STACK = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
PAGE_FONT = (
    ".portdeck-panel > section, #portdeck-rail { font-family: " + FONT_STACK
    + "; font-size: 15px; line-height: 1.5; }\n"
)
PAGE_TEXT = (
    f"#{VIEWER_EMPTY_ID}, #{DISCOVERY_EMPTY_ID}, #portdeck-press-off"
    + " { font-family: "
    + FONT_STACK + "; font-size: 15px; line-height: 1.5; color: var(--portdeck-text); }\n"
)
PANEL_LINES_STYLE = (
    f"#{VIEWER_HEADING_ID} {{ font-family: {FONT_STACK}; font-size: 1.05rem; "
    "font-weight: 650; color: var(--portdeck-text); }\n"
    f"#{DISCOVERY_HEADING_ID} {{ font-family: {FONT_STACK}; color: var(--portdeck-text); }}\n"
    f"#{DISCOVERY_INTRO_ID} {{ font-family: {FONT_STACK}; font-size: 15px; line-height: 1.5; "
    "color: var(--portdeck-muted); }\n"
)
PAGE_SPACING = (
    ".portdeck-panel > section { padding: 1em; margin-bottom: 1em; border-width: 1px; "
    "border-style: solid; border-radius: 8px; }\n"
    ".portdeck-panel > section table { border-width: 1px; border-style: solid; "
    "border-radius: 8px; }\n"
    ".portdeck-panel > section input, .portdeck-panel > section select, "
    ".portdeck-panel > section textarea, "
    ".portdeck-panel > section button { font: inherit; padding: 0.25em 0.5em; border-width: 1px; "
    "border-style: solid; border-radius: 6px; margin: 0.25em 0; max-width: 100%; "
    "box-sizing: border-box; }\n"
    ".portdeck-panel > section label { margin-right: 1em; }\n"
    ".portdeck-panel > section pre { overflow-x: auto; }\n"
)
CARD_TABLE_STYLE = (
    ".portdeck-panel > section table { width: 100%; border-collapse: separate; "
    "border-spacing: 0; overflow: hidden; }\n"
    ".portdeck-panel > section th { padding: 0.5em 0.75em; font-size: 0.75em; "
    "font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; text-align: left; "
    "white-space: nowrap; border-width: 0 0 1px 0; border-style: solid; }\n"
    ".portdeck-panel > section td { padding: 0.5em 0.75em; border-width: 0 0 1px 0; "
    "border-style: solid; }\n"
    ".portdeck-panel > section tbody tr:last-child > td { border-bottom-width: 0; }\n"
)
FORWARD_DOT_STYLE = (
    ".portdeck-panel > section [data-forward-state]::before { content: \"\"; "
    "display: inline-block; width: 0.6em; height: 0.6em; border-radius: 50%; "
    "margin-right: 0.35em; vertical-align: middle; background-color: var(--portdeck-dot); }\n"
)
CONTROL_STYLE = (
    ".portdeck-panel > section input:hover, .portdeck-panel > section select:hover, "
    ".portdeck-panel > section textarea:hover { border-color: var(--portdeck-accent); }\n"
    ".portdeck-panel > section td button { padding: 0.125em 0.5em; font-size: 0.875em; "
    "margin: 0; }\n"
    ".portdeck-panel > section label { display: block; font-size: 0.85em; "
    "color: var(--portdeck-muted); }\n"
    ".portdeck-panel > section label > input, .portdeck-panel > section label > select, "
    ".portdeck-panel > section label > textarea { display: block; "
    "font-size: calc(1em / 0.85); }\n"
    ".portdeck-panel > section #portdeck-batch-press { "
    "background-color: var(--portdeck-accent); border-color: var(--portdeck-accent); "
    "color: var(--portdeck-surface); font-weight: 600; }\n"
    ".portdeck-panel > section #portdeck-batch-press:hover { "
    "background-color: var(--portdeck-accent-fill); color: var(--portdeck-accent); }\n"
)
RESULT_TONES = {"ok": "--portdeck-on", "warning": "--portdeck-warn", "refused": "--portdeck-bad"}
ANSWER_SELECTOR = f'.portdeck-panel > section [{ANSWER_LIVE[0][0]}="{ANSWER_LIVE[0][1]}"]'
NOTICE_STYLE = (
    f"#portdeck-catalog #{CATALOG_EMPTY_ID} {{ margin: 0; padding: 1em 0.75em; "
    "text-align: center; }\n"
    f"#portdeck-catalog #{CATALOG_EMPTY_ID}:empty {{ display: none; }}\n"
    f"#{DISCOVERY_EMPTY_ID} {{ padding: 0.75em 1em; border-width: 1px; border-style: solid; "
    "border-radius: 8px; border-color: var(--portdeck-border); "
    "background-color: var(--portdeck-surface); }\n"
    + "".join(
        f'.portdeck-panel > section [data-outcome="{tone}"] {{ color: var({colour}); }}\n'
        for tone, colour in RESULT_TONES.items()
    )
    + f"{ANSWER_SELECTOR} {{ display: block; font-size: 0.85em; color: var(--portdeck-muted); }}\n"
)
ADD_BOX_STYLE = (
    f".portdeck-panel > section #{BATCH_SUMMARY_ID}, .portdeck-panel > section details {{ "
    "padding: 0.75em 1em; margin: 0.75em 0; border-width: 1px; border-style: solid; "
    "border-radius: 8px; border-color: var(--portdeck-border); "
    "background-color: var(--portdeck-surface); }\n"
    f".portdeck-panel > section #{BATCH_SUMMARY_ID}:has(> p:empty):has(> ul:empty) {{ "
    "padding: 0; margin: 0; border-width: 0; }\n"
    ".portdeck-panel > section details > summary { cursor: pointer; font-weight: 600; }\n"
)
DISABLED_STYLE = (
    ".portdeck-panel > section button:disabled, "
    ".portdeck-panel > section button:disabled:hover, "
    ".portdeck-panel > section button:disabled:active, "
    ".portdeck-panel > section #portdeck-batch-press:disabled, "
    ".portdeck-panel > section #portdeck-batch-press:disabled:hover, "
    ".portdeck-panel > section #portdeck-batch-press:disabled:active { "
    "color: var(--portdeck-muted); background-color: var(--portdeck-bg); "
    "border-color: var(--portdeck-border); opacity: 0.6; cursor: not-allowed; }\n"
)
PAGE_STYLE = (
    "<style>\n"
    '#portdeck-catalog td[data-col="namespace"], #portdeck-catalog td[data-col="service"], '
    "#portdeck-catalog .portdeck-word { max-width: min(16em, 14vw); overflow: hidden; "
    "text-overflow: ellipsis; white-space: nowrap; }\n"
    "#portdeck-catalog .portdeck-word { display: inline-block; vertical-align: bottom; }\n"
    "@media (prefers-color-scheme: light) {\n"
    "  #portdeck-shell { --portdeck-bg: #f6f7f9; --portdeck-surface: #ffffff; --portdeck-rail: "
    "#eef0f3; --portdeck-text: #1b1f24; --portdeck-muted: #5c6670; --portdeck-border: #d9dde2; "
    "--portdeck-accent: #2f6f9f; --portdeck-accent-fill: #e3eef7; --portdeck-hover: #e6e9ed; "
    "--portdeck-on: #1a7f37; --portdeck-off: #8a939c; --portdeck-warn: #9a6700; "
    "--portdeck-bad: #b42318; --portdeck-warn-fill: #fff8e6; --portdeck-warn-border: #ecd9a4; "
    "--portdeck-tag: #eef0f3; "
    "background-color: var(--portdeck-bg); }\n"
    "  .portdeck-panel > section { color-scheme: light; color: var(--portdeck-text); "
    "background-color: var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section table, .portdeck-panel > section td { color: "
    "var(--portdeck-text); background-color: var(--portdeck-surface); border-color: "
    "var(--portdeck-border); }\n"
    "  .portdeck-panel > section th { color: var(--portdeck-muted); background-color: "
    "var(--portdeck-bg); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section tbody tr:hover > td { background-color: var(--portdeck-hover); "
    "}\n"
    "  .portdeck-panel > section input, .portdeck-panel > section select, .portdeck-panel > "
    "section textarea, .portdeck-panel > section button { color: var(--portdeck-text); "
    "background-color: var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section button:hover, #portdeck-rail button:hover { background-color: "
    "var(--portdeck-hover); }\n"
    f'  .portdeck-panel > section [data-forward-state="{FORWARD_HOOK_ON}"] {{ color: #1a7f37; '
    "--portdeck-dot: #1a7f37; }\n"
    f'  .portdeck-panel > section [data-forward-state="{FORWARD_HOOK_OFF}"] {{ color: #9a3412; '
    "--portdeck-dot: #8a939c; }\n"
    "  .portdeck-panel > section .portdeck-banner { color: var(--portdeck-text); "
    "background-color: #fff8e6; border-color: #ecd9a4; }\n"
    "  #portdeck-rail { color-scheme: light; color: var(--portdeck-text); background-color: "
    "var(--portdeck-rail); border-color: var(--portdeck-border); }\n"
    "  #portdeck-rail button { color: var(--portdeck-text); background-color: "
    "var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "}\n"
    "@media (prefers-color-scheme: dark) {\n"
    "  #portdeck-shell { --portdeck-bg: #15181c; --portdeck-surface: #1d2126; --portdeck-rail: "
    "#191c21; --portdeck-text: #e6e9ec; --portdeck-muted: #9aa4ae; --portdeck-border: #343a42; "
    "--portdeck-accent: #6aa9d8; --portdeck-accent-fill: #1f3445; --portdeck-hover: #262b31; "
    "--portdeck-on: #3fb950; --portdeck-off: #7d8590; --portdeck-warn: #d4a72c; "
    "--portdeck-bad: #f47067; --portdeck-warn-fill: #2b2414; --portdeck-warn-border: #5a4a1f; "
    "--portdeck-tag: #2a2f36; "
    "background-color: var(--portdeck-bg); }\n"
    "  .portdeck-panel > section { color-scheme: dark; color: var(--portdeck-text); "
    "background-color: var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section table, .portdeck-panel > section td { color: "
    "var(--portdeck-text); background-color: var(--portdeck-surface); border-color: "
    "var(--portdeck-border); }\n"
    "  .portdeck-panel > section th { color: var(--portdeck-muted); background-color: "
    "var(--portdeck-bg); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section tbody tr:hover > td { background-color: var(--portdeck-hover); "
    "}\n"
    "  .portdeck-panel > section input, .portdeck-panel > section select, .portdeck-panel > "
    "section textarea, .portdeck-panel > section button { color: var(--portdeck-text); "
    "background-color: var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "  .portdeck-panel > section button:hover, #portdeck-rail button:hover { background-color: "
    "var(--portdeck-hover); }\n"
    f'  .portdeck-panel > section [data-forward-state="{FORWARD_HOOK_ON}"] {{ color: #3fb950; '
    "--portdeck-dot: #3fb950; }\n"
    f'  .portdeck-panel > section [data-forward-state="{FORWARD_HOOK_OFF}"] {{ color: #fb923c; '
    "--portdeck-dot: #7d8590; }\n"
    "  .portdeck-panel > section .portdeck-banner { color: var(--portdeck-text); "
    "background-color: #2b2414; border-color: #5a4a1f; }\n"
    "  #portdeck-rail { color-scheme: dark; color: var(--portdeck-text); background-color: "
    "var(--portdeck-rail); border-color: var(--portdeck-border); }\n"
    "  #portdeck-rail button { color: var(--portdeck-text); background-color: "
    "var(--portdeck-surface); border-color: var(--portdeck-border); }\n"
    "}\n"
    + PAGE_FONT + PAGE_TEXT + PANEL_LINES_STYLE + PAGE_SPACING + CARD_TABLE_STYLE
    + FORWARD_DOT_STYLE
    + CONTROL_STYLE
    + TOOLBAR_STYLE
    + SERVICES_HEAD_STYLE + NOTICE_STYLE
    + EMPTY_CARD_STYLE
    + ADD_BOX_STYLE
    + DISABLED_STYLE
    + RAIL_STYLE
    + WIDE_OPEN
    + RAIL_WIDE
    + "}\n"
    + NARROW_OPEN
    + RAIL_NARROW
    + "  #portdeck-catalog table, #portdeck-catalog tbody, "
    "#portdeck-catalog tr:not([hidden]), "
    "#portdeck-catalog td { display: block; width: 100%; box-sizing: border-box; }\n"
    "  #portdeck-catalog thead { position: absolute; width: 1px; height: 1px; "
    "overflow: hidden; clip-path: inset(50%); white-space: nowrap; }\n"
    '  #portdeck-catalog td[data-col="namespace"], #portdeck-catalog td[data-col="service"], '
    "#portdeck-catalog .portdeck-word { max-width: 100%; }\n"
    "  #portdeck-catalog tr { margin-bottom: 0.75em; }\n"
    "  #portdeck-catalog td[data-label]::before { content: attr(data-label); "
    "font-weight: bold; margin-right: 0.5em; }\n"
    "  #portdeck-catalog button, #portdeck-catalog input { max-width: 100%; "
    "white-space: normal; }\n"
    "  #portdeck-listing table, #portdeck-listing thead, #portdeck-listing tbody, "
    "#portdeck-listing tr, #portdeck-listing th, #portdeck-listing td { display: block; "
    "width: 100%; box-sizing: border-box; }\n"
    "  #portdeck-listing tr { margin-bottom: 0.75em; }\n"
    "}\n"
    "</style>\n"
)
