"""docs/SETUP.md is the setup document of record; its checkable claims are held true here."""

import argparse
import dataclasses
import json
import os
import re
import shlex
import tomllib
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest
from starlette.testclient import TestClient
from test_declarations import (
    BRANCH,
    DECLARED_HOME,
    HOME_PAGE,
    ISSUES,
    PICTURE_ADDRESS,
    SKILL_ADDRESS,
)

from portdeck import cli
from portdeck.call_history import CALL_HISTORY_MAX
from portdeck.forward import MAX_ATTEMPTS, REASON_PORT_TAKEN
from portdeck.page import ADDRESS_ANSWERING, CONTEXTS_ID, FREE_SEND
from portdeck.proxy import (
    ACCESS_LABEL,
    ACCESS_READ_ONLY,
    ACCESS_READ_WRITE,
    ADDRESS_CHECK_PATH,
    ADDRESS_LIST_ADD_LABEL,
    ADDRESS_LIST_CHECK_LABEL,
    ADDRESS_LIST_LINES_LABEL,
    ADDRESS_LIST_PORTS_LABEL,
    BATCH_SELECT_ALL,
    CATALOG_LOAD_AGAIN,
    CONTEXT_APPLY_PATH,
    DISCOVERY_NOT_ALLOWED,
    DISCOVERY_PATH,
    EDIT_APPLY_PATH,
    EDIT_DONE,
    EDIT_LABEL,
    EDIT_SAVED_AS,
    FREE_LABEL,
    HISTORY_LABEL,
    HISTORY_SEND,
    LISTED_PROBE_PATH,
    LISTENING_PATH,
    ONE_PRESS_PATH,
    PRESS_ADD_LABEL,
    REMOVE_APPLY_PATH,
    REMOVE_CANCEL_LABEL,
    REMOVE_CONFIRM_LABEL,
    REMOVE_LABEL,
    REQUEST_DROP,
    REQUEST_HEADER,
    SOURCE_LABEL,
    SOURCE_LABELS,
    TAB_DISCOVERY_LABEL,
    TOKEN_HEADER,
    WRITE_CONFIRM_LABEL,
)
from portdeck.registry import FIELDS, OPENAPI_FILE, load_registry
from portdeck.settings import DEFAULT_PORT, DEFAULT_REGISTRY, Settings, load_settings

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / "docs" / "SETUP.md").read_text()
README = (ROOT / "README.md").read_text()
SETUP_ADDRESS = f"{DECLARED_HOME}/blob/{BRANCH}/docs/SETUP.md"
INSTALLED = "Installed path"
CONTRIBUTOR = "Contributor path"


def _ci_run_steps() -> list[str]:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    return [m.group(1).strip() for m in re.finditer(r"^\s*- run: (.+)$", ci, re.MULTILINE)]


def _gate(text: str) -> list[str]:
    block = text.split("## The gate", 1)[1].split("```", 2)[1]
    return [line.strip() for line in block.strip().splitlines() if line.strip()]


def _template_settings(text: str) -> list[str]:
    """Every setting name in an env template, active (`KEY=`) or commented out (`# KEY=`)."""
    names = []
    for line in text.splitlines():
        key, sep, _ = line.removeprefix("# ").partition("=")
        if sep and key.isidentifier() and key == key.upper():
            names.append(key)
    return names


CONTROLS = {
    "start and stop": ("PORTDECK_PAGE_FORWARD",),
    "discovery": ("PORTDECK_DISCOVERY_CONTEXTS",),
    "allow a context": ("PORTDECK_DISCOVERY_CONTEXTS",),
    "add service": ("PORTDECK_PAGE_ADD_SERVICE",),
    "edit and remove": ("PORTDECK_PAGE_ADD_SERVICE",),
    "load again": (),
    HISTORY_LABEL: (),
    FREE_LABEL: (),
    "address check": ("PORTDECK_PAGE_ADD_SERVICE", "PORTDECK_PAGE_DISCOVERY"),
    "local ports": ("PORTDECK_PAGE_ADD_SERVICE", "PORTDECK_PAGE_DISCOVERY"),
    "probe": (
        "PORTDECK_PAGE_ADD_SERVICE",
        "PORTDECK_PAGE_DISCOVERY",
        "PORTDECK_DISCOVERY_CONTEXTS",
    ),
    "add listed services": (
        "PORTDECK_PAGE_DISCOVERY",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_PAGE_ADD_SERVICE",
    ),
}
DEFER_SETTING = "PORTDECK_UP_DEFER_FORWARD"
ONLY_START = "the start control is the only way a forward starts"
CONTROLS_OPENING = "The page has twelve controls "


def _steps(text: str) -> list[str]:
    """The numbered steps of the contributor path."""
    return [line for line in _section(text, CONTRIBUTOR).splitlines() if line[:1].isdigit()]


def _step_of(steps: list[str], command: str) -> int:
    indexes = [i for i, s in enumerate(steps) if f"`uv run portdeck {command}`" in s]
    assert len(indexes) == 1
    return indexes[0]


def _controls(text: str) -> dict[str, str]:
    section = text.split("\n## Page controls\n", 1)[1].split("\n## ", 1)[0]
    return {line.split("**")[1]: line for line in section.splitlines() if line.startswith("- **")}


def _pairing_failures(text: str) -> list[str]:
    """Each way a document's page-controls section departs from CONTROLS; empty when it matches."""
    section = text.split("\n## Page controls\n", 1)[1].split("\n## ", 1)[0]
    opening = section.split("\n- **", 1)[0]
    controls = _controls(text)
    if list(controls) != list(CONTROLS):
        return [f"controls: {list(controls)}"]
    failures = []
    no_setting = [name for name, needs in CONTROLS.items() if not needs]
    unnamed = [name for name in no_setting if name not in opening]
    if CONTROLS_OPENING not in opening or "three" in opening or unnamed:
        failures.append("opening")
    for name, needs in CONTROLS.items():
        expected = set(needs) | ({DEFER_SETTING} if name == "start and stop" else set())
        if set(re.findall(r"`(PORTDECK_[A-Z_]+)`", controls[name])) != expected:
            failures.append(name)
    for name in no_setting:
        if "PORTDECK_" in controls[name]:
            failures.append(f"{name}: needs no setting")
    for phrase in (f"newest {CALL_HISTORY_MAX} calls", f"`{HISTORY_SEND}`"):
        if phrase not in controls[HISTORY_LABEL]:
            failures.append(f"{HISTORY_LABEL}: {phrase}")
    if ONLY_START not in controls["start and stop"]:
        failures.append("start and stop: deferred start")
    return failures


class _Recorder(Mapping):
    """An empty settings mapping that records every key the code looks up, in order."""

    def __init__(self):
        self.keys: list[str] = []

    def __getitem__(self, key):
        self.keys.append(key)
        raise KeyError(key)

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0


def _settings_read() -> set[str]:
    """Every setting name load_settings reads, taken from the code, not from a kept list."""
    recorder = _Recorder()
    load_settings(recorder)
    return set(recorder.keys)


def _setting_entries(text: str) -> dict[str, str]:
    """Each `- `KEY`:` bullet of the Settings section, its continuation lines joined."""
    section = text.split("\n## Settings\n", 1)[1].split("\n## ", 1)[0]
    entries: dict[str, str] = {}
    current = None
    for line in section.splitlines():
        if line.startswith("- `"):
            current = line[3:].split("`", 1)[0]
            entries[current] = line
        elif current and line.startswith("  "):
            entries[current] += " " + line.strip()
        else:
            current = None
    return entries


def test_the_documented_gate_is_the_one_ci_runs():
    """Fails if SETUP.md's contributor path and ci.yml name different gate commands."""
    assert _gate(_section(SETUP, CONTRIBUTOR)) == _ci_run_steps()


def test_every_template_setting_is_documented():
    """Fails if a key in .env.example has no matching entry in docs/SETUP.md."""
    names = _template_settings((ROOT / ".env.example").read_text())
    assert names == [
        "PORTDECK_PORT",
        "PORTDECK_REGISTRY",
        "PORTDECK_CONTEXT_DENY",
        "PORTDECK_PAGE_FORWARD",
        "PORTDECK_PAGE_ADD_SERVICE",
        "PORTDECK_PAGE_DISCOVERY",
        "PORTDECK_FORWARD_STEADY_SECONDS",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_UP_DEFER_FORWARD",
        "PORTDECK_REFUSE_NOT_FORWARDED",
        "PORTDECK_UP_END_LEFTOVERS",
    ]
    assert [key for key in names if f"`{key}`" not in SETUP] == []


def test_the_documented_check_command_exists():
    """Fails if the `portdeck settings` command named in step 5 stops being accepted."""
    assert "uv run portdeck settings" in SETUP
    assert cli._build_parser().parse_args(["settings"]).command == "settings"


def test_the_documented_services_command_exists():
    """Fails if the `portdeck services` command named in step 7 stops being accepted."""
    assert "uv run portdeck services" in SETUP
    assert cli._build_parser().parse_args(["services"]).command == "services"


def test_the_documented_serve_command_exists():
    """Fails if the `portdeck serve` command named in step 8 stops being accepted."""
    assert "uv run portdeck serve" in SETUP
    assert cli._build_parser().parse_args(["serve"]).command == "serve"


def test_the_services_file_example_loads(tmp_path):
    """Fails if the services file example in docs/SETUP.md stops loading as two services."""
    section = SETUP.split("## The services file", 1)[1]
    example = section.split("```toml\n", 1)[1].split("```", 1)[0]
    path = tmp_path / "services.toml"
    path.write_text(example)
    assert [s.name for s in load_registry(path)] == ["demo-orders", "sample-billing"]


def test_the_documented_first_run_step_matches_up(tmp_path):
    """Fails if the first-run step in docs/SETUP.md drifts from what `portdeck up` creates."""
    assert "uv run portdeck up" in SETUP
    assert "owner-only (`0600`" in SETUP
    assert f"`{cli.EMPTY_SERVICES.strip()}`" in SETUP
    assert cli._build_parser().parse_args(["up"]).command == "up"
    path = tmp_path / "services.toml"
    path.write_text(cli.EMPTY_SERVICES)
    assert load_registry(path) == ()


def test_every_services_file_key_is_documented():
    """Fails if a services file key, or the openapiFile rules, are missing from docs/SETUP.md."""
    section = SETUP.split("## The services file", 1)[1]
    keys = [k for k, _, _ in FIELDS] + [OPENAPI_FILE]
    assert [key for key in keys if f"`{key}`" not in section] == []
    assert "never both" in section
    assert "against the folder holding the services file" in section


def test_the_local_document_example_loads(tmp_path):
    """Fails if the local document example in docs/SETUP.md stops loading as one service."""
    section = SETUP.split("## The services file", 1)[1]
    example = section.split("```toml\n")[2].split("```", 1)[0]
    path = tmp_path / "services.toml"
    path.write_text(example)
    (service,) = load_registry(path)
    assert service.name == "demo-inventory"
    assert service.openapi_file == tmp_path / "specs" / "demo-inventory.json"
    assert service.openapi_path is None


def test_the_up_step_comes_before_serve_and_forward():
    """Fails if docs/SETUP.md stops leading with `up` and offering serve and forward after it."""
    steps = _steps(SETUP)
    up, serve, fwd = _step_of(steps, "up"), _step_of(steps, "serve"), _step_of(steps, "forward")
    assert up < serve and up < fwd
    assert "instead of `up`" in steps[serve] and "instead of `up`" in steps[fwd]


FROM_CLONE = "uv run portdeck"
PATHS = (
    (INSTALLED, "portdeck", ["settings", "set", "up", "services"]),
    (CONTRIBUTOR, FROM_CLONE, ["settings", "up", "services", "serve", "forward"]),
)
FILE_CREATOR = "up"
FILE_NEEDERS = ("services", "serve", "forward", "edit", "remove")
NO_CREATOR = "no step creates the services file"
FIRST_RUN_SECTIONS = (
    (SETUP, INSTALLED, "portdeck"),
    (SETUP, CONTRIBUTOR, FROM_CLONE),
)


def _path_commands(section: str, command: str) -> list[list[str]]:
    """The arguments of each code span in a section that starts with `command`, in order."""
    return [shlex.split(args) for args in re.findall(rf"`{command} ([^`]+)`", section)]


def test_every_documented_path_command_is_accepted():
    """Fails if either path names no command, reorders one or names one the parser refuses."""
    for heading, command, expected in PATHS:
        commands = _path_commands(_section(SETUP, heading), command)
        assert [args[0] for args in commands] == expected
        for args in commands:
            assert cli._build_parser().parse_args(args).command == args[0]


def test_the_installed_path_comes_first_and_needs_no_clone():
    """Fails if a path is missing, out of order, or `uv run` appears outside the contributor's."""
    headings = [line[3:] for line in SETUP.splitlines() if line.startswith("## ")]
    assert [h for h in headings if h in (INSTALLED, CONTRIBUTOR)] == [INSTALLED, CONTRIBUTOR]
    installed = _section(SETUP, INSTALLED)
    assert [text for text in ("git clone", "uv run", ".env.example") if text in installed] == []
    assert "uv run" not in SETUP.replace(_section(SETUP, CONTRIBUTOR), "")


def _first_run_failures(section: str, command: str) -> list[str]:
    """The commands needing the services file that come before the one creating it."""
    commands = [args[0] for args in _path_commands(section, command)]
    if FILE_CREATOR not in commands:
        return [NO_CREATOR]
    return [c for c in commands[: commands.index(FILE_CREATOR)] if c in FILE_NEEDERS]


def test_the_first_run_steps_create_the_services_file_before_using_it():
    """Fails if a first-run step needs the services file before `up` has created it."""
    assert {FILE_CREATOR, *FILE_NEEDERS, "settings", "set"} == set(_commands())
    for text, heading, command in FIRST_RUN_SECTIONS:
        section = _section(text, heading)
        assert ["services"] in _path_commands(section, command)
        assert _first_run_failures(section, command) == []


def test_the_first_run_check_reports_a_wrong_order_and_a_missing_creator():
    """Fails if the first-run check misses a wrong order or a missing `up` step."""
    for text, heading, command in FIRST_RUN_SECTIONS:
        lines = _section(text, heading).splitlines()
        assert "services" in _first_run_failures("\n".join(reversed(lines)), command)
        rest = [line for line in lines if f"`{command} up`" not in line]
        assert _first_run_failures("\n".join(rest), command) == [NO_CREATOR]


def test_the_contributor_path_starts_with_a_clone_not_called_private():
    """Fails if the contributor path stops starting with a clone or calls the repository private."""
    assert _steps(SETUP)[0] == "1. Clone the `portdeck` repository and enter it."
    assert "private `portdeck`" not in SETUP


def test_the_readme_names_up_as_the_one_command():
    """Fails if README.md or SETUP.md stops leading with `up` as the one command."""
    text = " ".join(README.split())
    assert "`portdeck up` is the one command" in text
    commands = _section(SETUP, "Commands")
    up = commands.index("`portdeck up`")
    assert up < commands.index("`portdeck serve`")
    assert up < commands.index("`portdeck forward`")


def test_setup_pairs_each_page_control_with_its_setting():
    """Fails if SETUP.md drops one of the page controls or names wrong settings."""
    assert len(CONTROLS) == 12
    assert _pairing_failures(SETUP) == []
    named = {s for needs in CONTROLS.values() for s in needs} | {DEFER_SETTING}
    assert named <= _settings_read()


def test_dropping_the_recent_calls_entry_is_seen():
    """Fails if SETUP.md can lose its recent calls entry unnoticed."""
    rest = [name for name in CONTROLS if name != HISTORY_LABEL]
    mutated = SETUP.replace(_controls(SETUP)[HISTORY_LABEL] + "\n", "", 1)
    assert _pairing_failures(mutated) == [f"controls: {rest}"]


def test_the_pairing_check_fails_without_the_deferred_start_setting():
    """Fails if dropping PORTDECK_UP_DEFER_FORWARD from the start and stop entry goes unseen."""
    entry = _controls(SETUP)["start and stop"]
    mutated = SETUP.replace(entry, entry.replace(f"`{DEFER_SETTING}`", ""), 1)
    assert mutated != SETUP
    assert "start and stop" in _pairing_failures(mutated)


EVIDENCE = {
    "start and stop": (
        ("/forward/{service}/start", "/forward/{service}/stop"),
        ('id="portdeck-forward-script"',),
    ),
    "discovery": ((DISCOVERY_PATH,), ('id="portdeck-listing-run"',)),
    "allow a context": ((CONTEXT_APPLY_PATH,), (f'id="{CONTEXTS_ID}"',)),
    "add service": (("/services/add",), ('id="portdeck-add-preview"',)),
    "edit and remove": (
        (EDIT_APPLY_PATH, REMOVE_APPLY_PATH),
        ('id="portdeck-edit"', 'id="portdeck-remove-script"'),
    ),
    "load again": (("/spec/{service}",), (json.dumps(CATALOG_LOAD_AGAIN),)),
    HISTORY_LABEL: (("/calls/{service}",), ('id="portdeck-history-view"',)),
    FREE_LABEL: (("/proxy/{service}/{path:path}",), ('id="portdeck-free-send"',)),
    "address check": ((ADDRESS_CHECK_PATH,), ('id="portdeck-add-address-list-check"',)),
    "local ports": ((LISTENING_PATH,), ('id="portdeck-add-address-list-ports"',)),
    "probe": ((LISTED_PROBE_PATH, ONE_PRESS_PATH), ('id="portdeck-batch-press"',)),
    "add listed services": ((ONE_PRESS_PATH,), ('id="portdeck-batch-environment"',)),
}
SWITCHES = [f"PORTDECK_{f.name.upper()}" for f in dataclasses.fields(Settings) if f.default is True]
REFUSES = "every Kubernetes context until one is allowed"
FROM_PAGE = "from the page itself"
STALE = ("Turned on by", "settings turn it on", "every setting off", "that need no setting")
UP = "With nothing set it is on under `portdeck up` and off under `portdeck serve`."
BOTH = "With nothing set it is on under `portdeck up` and on under `portdeck serve`."
NO_SWITCH = "No setting turns it off"
NEVER_SERVES = "`portdeck serve` never serves"
REFUSING = ("discovery", "probe", "add listed services")
SAFETY = "Safety model and its limits"


@pytest.fixture
def run_command(tmp_path, monkeypatch):
    """Runs `up` or `serve` as the command line does, with only the listener replaced."""

    def run(command, use, **env):
        for key in [key for key in os.environ if key.startswith("PORTDECK_")]:
            monkeypatch.delenv(key)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("HOME", str(tmp_path))
        example = _section(SETUP, "The services file").split("```toml\n", 1)[1].split("```", 1)[0]
        path = Path(DEFAULT_REGISTRY).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(example)
        results = []

        def listen(app, host, port):
            client = TestClient(app, base_url=f"http://{host}:{port}", client=(host, 50000))
            results.append(use(client))

        monkeypatch.setattr(cli, "_run_server", listen)
        with pytest.raises(SystemExit) as stopped:
            cli.main([command])
        assert stopped.value.code == 0
        (result,) = results
        return result

    return run


def _served(client) -> list[str]:
    """The controls whose routes are all served and whose page texts are all on the page."""
    routes = {getattr(route, "path", None) for route in client.app.routes}
    page = client.get("/").text
    return [
        name
        for name, (paths, texts) in EVIDENCE.items()
        if routes.issuperset(paths) and all(text in page for text in texts)
    ]


@dataclasses.dataclass(frozen=True)
class _Built:
    """What each command serves with nothing set, and the switches that remove each control."""

    up: list[str]
    serve: list[str]
    off: dict[str, list[str]]


@pytest.fixture
def built(run_command):
    up = run_command("up", _served)
    without = {switch: run_command("up", _served, **{switch: "0"}) for switch in SWITCHES}
    off = {name: [s for s in SWITCHES if name not in without[s]] for name in up}
    return _Built(up=up, serve=run_command("serve", _served), off=off)


def _listed(names: list[str]) -> str:
    """The names as 'a, b and c'; a single name is just that name."""
    return " and ".join(part for part in (", ".join(names[:-1]), *names[-1:]) if part)


def _entry_holds(entry: str, name: str, built: _Built) -> bool:
    """Whether a control's entry states its built state and its built turn-off switches, once."""
    state, other = (BOTH, UP) if name in built.serve else (UP, BOTH)
    if (entry.count(state), entry.count(other), entry.count("With nothing set")) != (1, 0, 1):
        return False
    if not built.off[name]:
        return entry.count(NO_SWITCH) == 1 and "To turn it off" not in entry
    switches = " or ".join(f"`{s}`" for s in built.off[name])
    turn_off = f"To turn it off, set {switches} to `0`, `false`, `off` or `no`."
    return entry.count(turn_off) == 1 and NO_SWITCH not in entry


def _serves_only(built: _Built) -> str:
    """The summary's clause naming the controls `serve` serves."""
    return f"serves only the {_listed(built.serve)} controls"


def _summary_failures(text: str, heading: str, built: _Built) -> list[str]:
    """Each stale phrase in a document, and the heading if its section lacks the summary."""
    flat = " ".join(text.split())
    failures = [f"stale: {phrase}" for phrase in STALE if phrase in flat]
    summary = (
        "nothing set, `portdeck up` serves every page control and "
        f"`portdeck serve` {_serves_only(built)}"
    )
    opening = _section(text, heading).split("\n- **", 1)[0]
    if not all(phrase in opening for phrase in (summary, REFUSES, FROM_PAGE)):
        failures.append(heading)
    return failures


def _state_failures(text: str, built: _Built) -> list[str]:
    """Each way SETUP.md departs from what the built apps serve; empty when it matches."""
    failures = _summary_failures(text, "Page controls", built)
    if built.up != list(CONTROLS):
        return [*failures, f"up serves only: {built.up}"]
    steps = _steps(text)
    if _serves_only(built) not in steps[_step_of(steps, "serve")]:
        failures.append("serve step")
    controls = _controls(text)
    for name in CONTROLS:
        if not _entry_holds(controls[name], name, built):
            failures.append(name)
        if name in REFUSING and not (REFUSES in controls[name] and FROM_PAGE in controls[name]):
            failures.append(f"{name}: refusal")
    entries = _setting_entries(text)
    for switch in SWITCHES:
        names = [name for name in CONTROLS if switch in built.off[name]]
        if not names:
            continue
        entry = entries[switch]
        named = f"the page's {_listed(names)} control" in entry
        on_when_blank = "on when blank" in entry or "Default blank: on" in entry
        if not (named and on_when_blank and NEVER_SERVES in entry):
            failures.append(switch)
    contexts = entries["PORTDECK_DISCOVERY_CONTEXTS"]
    if not all(phrase in contexts for phrase in (REFUSES, FROM_PAGE, NEVER_SERVES)):
        failures.append("PORTDECK_DISCOVERY_CONTEXTS")
    return failures


def test_both_documents_state_what_each_command_serves_with_nothing_set(built):
    """Fails if SETUP.md or README.md's safety section differs from what is really served."""
    assert list(EVIDENCE) == list(CONTROLS)
    assert set(SWITCHES) <= _settings_read()
    assert _state_failures(SETUP, built) == []
    assert _summary_failures(README, SAFETY, built) == []
    assert "is on under `portdeck up` and off under `portdeck serve`" in _dashboard()


def test_a_contradicting_statement_in_either_document_is_seen(built):
    """Fails if a wrong state, turn-off or summary in either document goes unseen."""
    for name, entry in _controls(SETUP).items():
        serve = "on" if name in built.serve else "off"
        flipped = "off" if name in built.serve else "on"
        for old, new in (
            ("on under `portdeck up`", "off under `portdeck up`"),
            (f"{serve} under `portdeck serve`", f"{flipped} under `portdeck serve`"),
            ("turn", "keep"),
        ):
            assert old in entry
            mutated = SETUP.replace(entry, entry.replace(old, new), 1)
            assert _state_failures(mutated, built) == [name]
    for old in ("serves every page control", "serves only the load again, "):
        assert old in SETUP and old in README
        assert _state_failures(SETUP.replace(old, "serves "), built) != []
        assert _summary_failures(README.replace(old, "serves "), SAFETY, built) == [SAFETY]
    line = "\n- every page control stays off until its settings turn it on;"
    assert _state_failures(SETUP + line, built) == ["stale: settings turn it on"]
    assert _summary_failures(README + line, SAFETY, built) == ["stale: settings turn it on"]


def test_the_listing_and_probe_refuse_every_context_with_nothing_set(run_command, kubectl):
    """Fails if, with nothing set, the listing, probe or one press accepts a context."""
    listed = {"context": "demo-cluster", "namespace": "demo", "service": "demo-orders"}

    def ask(client):
        token = re.search(r'"([A-Za-z0-9_-]{43})"', client.get("/").text)[1]
        headers = {TOKEN_HEADER: token, REQUEST_HEADER: "1"}
        return [
            client.get(DISCOVERY_PATH, params=listed, headers=headers),
            client.post(LISTED_PROBE_PATH, params=listed, headers=headers),
            client.post(ONE_PRESS_PATH, json={"selected": [listed]}, headers=headers),
        ]

    answers = run_command("up", ask)
    assert [answer.status_code for answer in answers] == [403, 403, 403]
    assert [DISCOVERY_NOT_ALLOWED in answer.text for answer in answers] == [True, True, True]
    assert kubectl.calls == []


def test_the_documented_control_settings_are_the_ones_read():
    """Fails if load_settings stops reading the setting names the documents give the controls."""
    s = load_settings(
        {
            "PORTDECK_PAGE_FORWARD": "0",
            "PORTDECK_PAGE_ADD_SERVICE": "0",
            "PORTDECK_DISCOVERY_CONTEXTS": "demo-cluster",
        }
    )
    assert (s.page_forward, s.page_add_service, s.discovery_contexts) == (
        False,
        False,
        ("demo-cluster",),
    )
    assert load_settings({}).page_forward is True
    assert load_settings({}).page_add_service is True
    assert load_settings({}).discovery_contexts == ()


def test_every_setting_the_code_reads_is_documented_with_its_default():
    """Fails if a setting load_settings reads is missing from SETUP.md or lacks its default."""
    read = _settings_read()
    assert len(read) == 11
    entries = _setting_entries(SETUP)
    assert sorted(entries) == sorted(read)
    assert [key for key, entry in entries.items() if "Default" not in entry] == []
    assert f"Default {DEFAULT_PORT}." in entries["PORTDECK_PORT"]
    assert f"Default `{DEFAULT_REGISTRY}`" in entries["PORTDECK_REGISTRY"]


def test_the_deferred_start_entry_needs_the_page_forward_switch():
    """Fails if SETUP.md's deferred-start entry drops its default or its page-forward need."""
    entry = _setting_entries(SETUP)["PORTDECK_UP_DEFER_FORWARD"]
    assert "Default blank: on" in entry
    assert "needs the page's start and stop switch, `PORTDECK_PAGE_FORWARD`, on" in entry
    assert "PORTDECK_PAGE_FORWARD" in cli.DEFER_NEEDS_PAGE_FORWARD
    assert load_settings({}).up_defer_forward is True


README_HEADINGS = (
    "## Set it up with your AI coding agent",
    "## What portdeck is and is not",
    "## How it compares",
    "## When you do not need it",
    "## Where your data goes",
    "## Requirements and install",
    "## Quick start",
    "### 1. Make the demo folder",
    "### 2. Start the stand-in API",
    "### 3. Start portdeck",
    "### 4. Open the page and send a request",
    "## How it works",
    "## Use your own services",
    "## Safety model and its limits",
    "## Versions",
    "## Links",
    "## Report a problem",
    "## Licence",
)
REFERENCES = {
    "Use your own services": (INSTALLED, "The services file"),
    "Links": ("Commands", "Dashboard", "Page controls", "Settings", "Troubleshooting"),
}
LOCAL_HOSTS = ("127.0.0.1", "localhost")
# The one outside host README.md may name: it serves the licence and Python badges.
BADGE_HOST = "img.shields.io"
URL_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s`)<>\]]+")
IPV4_PATTERN = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _section(text: str, heading: str) -> str:
    """The body of one level-2 section, up to the next level-2 heading."""
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def _commands() -> list[str]:
    """The subcommand names the live parser accepts."""
    actions = [a for a in cli._build_parser()._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(actions) == 1
    return list(actions[0].choices)


def _nonlocal_hosts(text: str) -> list[str]:
    """Every URL host, then every IPv4 address, in the text that is neither a local host nor
    the badge host. An address under the declared home page, and the skill's address, are left
    out."""
    urls = [
        u
        for u in URL_PATTERN.findall(text)
        if not u.startswith(f"{DECLARED_HOME}/") and u != SKILL_ADDRESS
    ]
    hosts = [urlsplit(u).hostname for u in urls] + IPV4_PATTERN.findall(text)
    return [h for h in hosts if h not in (*LOCAL_HOSTS, BADGE_HOST)]


def test_the_readme_has_no_seed_status():
    """Fails if README.md still calls portdeck a seed."""
    assert "seed" not in README.lower()


def test_the_readme_has_every_required_section_in_order():
    """Fails if a README.md heading of any level is added, removed, renamed or moved."""
    assert [line for line in README.splitlines() if line.startswith("#")] == list(README_HEADINGS)


def test_setup_names_every_command_the_parser_accepts():
    """Fails if SETUP.md's Commands section misses a parser command or wraps a bullet."""
    commands = _commands()
    assert len(commands) == 8
    section = _section(SETUP, "Commands")
    named = [
        line.split("`", 2)[1].split()[1]
        for line in section.splitlines()
        if line.startswith("- `portdeck ")
    ]
    assert sorted(named) == sorted(commands)
    assert [line for line in section.splitlines() if line.startswith("  ")] == []


def test_the_readme_points_each_reference_at_its_setup_section():
    """Fails if a README.md section lists entries again or one of its SETUP.md links breaks."""
    for heading, targets in REFERENCES.items():
        section = _section(README, heading)
        links = re.findall(rf"\]\({re.escape(SETUP_ADDRESS)}#([^)]+)\)", section)
        assert links == [target.lower().replace(" ", "-") for target in targets]
        assert [t for t in targets if SETUP.count(f"\n## {t}\n") != 1] == []
        lines = section.splitlines()
        assert [x for x in lines if x.startswith("- ") and not x.startswith("- [")] == []


def test_the_readme_leaves_defaults_to_setup():
    """Fails if README.md states a default value."""
    assert str(DEFAULT_PORT) not in README
    assert str(DEFAULT_REGISTRY) not in README


def test_the_readme_services_example_loads_with_setup_names(tmp_path):
    """Fails if README.md's services example does not load or uses names not in SETUP.md."""
    assert README.count("```toml\n") == 2
    (example,) = _blocks(_section(README, "Use your own services"), "toml")
    path = tmp_path / "services.toml"
    path.write_text(example)
    services = load_registry(path)
    assert [s.address is None for s in services] == [True, False]
    setup_examples = _section(SETUP, "The services file")
    for service in services:
        if service.address is not None:
            continue
        for value in (service.name, service.context, service.namespace, service.target):
            assert f'"{value}"' in setup_examples


def test_every_readme_host_is_local():
    """Fails if README.md names an outside address that is neither on the badge host nor under
    the declared home page."""
    assert _nonlocal_hosts(README) == []
    assert "`127.0.0.1`" in README


def test_the_host_check_reports_a_remote_host():
    """Fails if the host check misses a remote URL host or a remote IPv4 address."""
    assert _nonlocal_hosts(README + "\nhttp://example.com/\n10.0.0.1\n") == [
        "example.com",
        "10.0.0.1",
    ]


def test_the_host_check_admits_only_addresses_under_the_declared_home_page():
    """Fails if an address under the home page is refused, or another one passes with it."""
    shown = f"![a picture]({PICTURE_ADDRESS})\n[the guide]({SETUP_ADDRESS}#settings)"
    assert _nonlocal_hosts(shown) == []
    for other in (
        "https://example.com/docs/readme-demo.png",
        HOME_PAGE,
        SETUP_ADDRESS.replace(HOME_PAGE, f"{HOME_PAGE}-old"),
        SETUP_ADDRESS.replace("/pyultrasync/", "/someone-else/"),
    ):
        assert _nonlocal_hosts(f"{shown}\n[it]({other})") == [urlsplit(other).hostname], other


def test_the_host_check_admits_the_one_badge_host_and_no_look_alike():
    """Fails if the badge host is refused, or a host that only contains its name passes."""
    assert _nonlocal_hosts(f"https://{BADGE_HOST}/badge/a-b-blue") == []
    for other in (f"{BADGE_HOST}.example.com", f"not{BADGE_HOST}", "shields.io", "example.com"):
        assert _nonlocal_hosts(f"https://{other}/{BADGE_HOST}/a") == [other]
    assert _nonlocal_hosts(f"https://{BADGE_HOST}@example.com/a") == ["example.com"]


SAFETY_LIMITS = (
    "each forward's local port can be reached by any program on this machine without the token",
    "`readOnly` is enforced only on the proxy route",
)


def _python_range() -> str:
    """The one supported Python range, read from pyproject.toml's requires-python."""
    spec = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"]
    match = re.fullmatch(r">=3\.(\d+),<3\.(\d+)", spec)
    assert match is not None
    low, high = int(match.group(1)), int(match.group(2)) - 1
    return f'Python 3.{low} to 3.{high} (`requires-python = "{spec}"` in `pyproject.toml`)'


def test_both_documents_state_the_one_declared_python_range():
    """Fails if README.md or SETUP.md states a Python range other than pyproject.toml's, or two."""
    stated_in_full = _python_range()
    in_words = stated_in_full.split(" (", 1)[0]
    for text, heading, stated in (
        (README, "Requirements and install", in_words),
        (SETUP, "Requirements", stated_in_full),
    ):
        requirements = _section(text, heading)
        assert stated in requirements
        assert "or newer" not in requirements
        assert text.count("Python 3.") == 1


def test_the_python_badge_states_the_declared_range():
    """Fails if README.md's Python badge or its alt text states another range than declared."""
    versions = _python_range().split(" (", 1)[0].removeprefix("Python ")
    badges = re.findall(
        rf'<img src="https://{BADGE_HOST}/badge/python-([^"]+)" alt="([^"]+)">', README
    )
    assert badges == [(f"{quote(versions)}-blue", f"Python: {versions}")]


def test_the_readme_states_the_forward_retry_limit_the_code_uses():
    """Fails if README.md states a forward attempt limit other than the code's."""
    flat = " ".join(_section(README, "Use your own services").split())
    assert re.findall(r"at most (\d+) attempts in a row", flat) == [str(MAX_ATTEMPTS)]


def test_the_readme_says_what_a_version_promises_before_1_0():
    """Fails if README.md's Versions section says anything but the one promise."""
    assert _section(README, "Versions").strip() == (
        "Before 1.0, a minor version may change behaviour; the changelog says what."
    )


def test_the_readme_says_where_to_report_a_problem():
    """Fails if README.md's report section loses the issues address or a link to a guide."""
    closing = _section(README, "Report a problem")
    assert f"<{ISSUES}>" in closing
    for name in ("SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md"):
        assert f"]({DECLARED_HOME}/blob/{BRANCH}/{name})" in closing
        assert (ROOT / name).is_file()


def test_the_readme_states_the_forward_port_and_read_only_limits():
    """Fails if README.md stops saying forward ports skip the token and readOnly is proxy-only."""
    limits = " ".join(_section(README, "Safety model and its limits").split())
    assert [limit for limit in SAFETY_LIMITS if limit not in limits] == []


VIEWER_ORIGIN = (
    "page loads its API viewer from portdeck's own origin, pinned to an exact version, and names"
    " no outside host to load anything from"
)


def test_the_readme_limits_say_the_viewer_loads_from_portdeck():
    """Fails if README.md's limits stop saying the page loads its viewer from portdeck itself."""
    limits = " ".join(_section(README, "Safety model and its limits").split())
    assert f"- the {VIEWER_ORIGIN};" in limits


STOP_PHRASES = (
    "Ctrl-C or a plain `kill`",
    "either one ends every forward",
    "A forced kill (`kill -9`)",
    "a crash leaves the forwards running and holding their local ports",
)


def test_the_readme_opening_says_the_viewer_loads_from_portdeck():
    """Fails if README.md's opening drops the own-origin sentence or README.md names a CDN."""
    opening = " ".join(_section(README, "What portdeck is and is not").split())
    assert f"The {VIEWER_ORIGIN}." in opening
    assert "exception" not in opening
    assert "CDN" not in README


def test_setup_troubleshooting_points_at_leftover_forwards():
    """Fails if SETUP.md's port-taken entry stops pointing at leftover forwards first."""
    entries = [
        line
        for line in _section(SETUP, "Troubleshooting").splitlines()
        if line.startswith(f"- `{REASON_PORT_TAKEN}`:")
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert "`PORTDECK_UP_END_LEFTOVERS`" in entry
    assert "PORTDECK_UP_END_LEFTOVERS" in _settings_read()
    assert entry.index("`kubectl port-forward`") < entry.index("`localPort`")
    assert "default" not in entry.lower()


def test_the_up_entry_leads_to_how_to_stop_and_what_a_forced_kill_leaves():
    """Fails if SETUP.md's `up` command entry stops leading to the step that says how to stop."""
    lines = _section(SETUP, "Commands").splitlines()
    (up,) = [line for line in lines if line.startswith("- `portdeck up`: ")]
    steps = _steps(SETUP)
    number = _step_of(steps, "up") + 1
    assert f"in step {number} of the [{CONTRIBUTOR}](#contributor-path)" in up
    assert [phrase for phrase in STOP_PHRASES if phrase not in steps[number - 1]] == []


def test_the_setup_up_step_says_how_to_stop_and_what_a_forced_kill_leaves():
    """Fails if SETUP.md's up step stops saying how to stop and what a forced kill leaves."""
    steps = _steps(SETUP)
    assert len(steps) == 9
    up = steps[_step_of(steps, "up")]
    assert [phrase for phrase in STOP_PHRASES if phrase not in up] == []
    assert SETUP.count(STOP_PHRASES[3]) == 1


def _ci_node_version() -> str:
    """The one `node-version` value ci.yml pins."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    prefix = 'node-version: "'
    stripped = [line.strip() for line in ci.splitlines()]
    values = [s.removeprefix(prefix).removesuffix('"') for s in stripped if s.startswith(prefix)]
    assert len(values) == 1
    return values[0]


def test_setup_names_the_node_version_ci_installs():
    """Fails if SETUP.md's Requirements stops naming CI's pinned Node or the fail-not-skip rule."""
    requirements = " ".join(_section(SETUP, "Requirements").split())
    assert f"Node.js {_ci_node_version()}, the exact version CI installs" in requirements
    assert "fail rather than skip without it" in requirements


ON_BY_DEFAULT_RULE = (
    "New behaviour ships on by default; a setting is added only where a change spends, "
    "publishes outward or deletes irreversibly."
)


def test_only_the_design_states_the_on_by_default_rule():
    """Fails if DESIGN.md drops the on-by-default rule, SETUP.md states it, or either keeps the
    default-off one."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    setup = " ".join(SETUP.split())
    assert ON_BY_DEFAULT_RULE in design
    for part in ON_BY_DEFAULT_RULE.rstrip(".").split("; "):
        assert part not in setup
    for text in (design, setup):
        assert "lands dark" not in text
        assert "behind a default-off setting" not in text


def test_the_documents_state_deferred_start_on_when_blank():
    """Fails if SETUP.md stops stating deferred start's on-when-blank behaviour."""
    assert load_settings({}).up_defer_forward is True
    assert load_settings({"PORTDECK_PAGE_FORWARD": "0"}).up_defer_forward is False
    setup = " ".join(_setting_entries(SETUP)["PORTDECK_UP_DEFER_FORWARD"].split())
    assert "so a plain `portdeck up` starts no service" in setup
    assert "Default blank: on when `PORTDECK_PAGE_FORWARD` is on" in setup
    assert (
        "off when `PORTDECK_PAGE_FORWARD` is off, so `up` starts every forward at launch"
    ) in setup
    assert "except those of the services named on its command line, which still start" in setup
    assert (
        "Set to `0`, `false`, `off` or `no` to turn it off, and "
        "`up` starts every forward at launch"
    ) in setup
    assert "Set explicitly on, the deferred start needs" in setup
    entry = _controls(SETUP)["start and stop"]
    assert "except those of services named on its command line" in entry
    assert "a plain `up` starts no forward at launch" in _section(SETUP, "Commands")


DENY_LIMIT = "the deny-list guards only what portdeck starts, not what you start"
DENY_URL = "it is never consulted for any URL service"
OUTBOUND_GUARDS = (
    "the fetch of a registered service's API document follows a redirect only to the same scheme, "
    "host and port, at most 3 times, and a proxied call's redirect is handed back unfollowed; "
    "- a call to a service always verifies certificates, and no "
    "portdeck token, cookie or kubeconfig credential is sent to any service"
)


def test_the_readme_names_both_service_kinds():
    """Fails if README.md's opening stops naming Kubernetes services and URL services."""
    opening = " ".join(_section(README, "What portdeck is and is not").split())
    assert "Kubernetes services" in opening
    assert "URL services" in opening
    assert "on this machine or on a remote host" in opening


def test_the_readme_drops_the_kubernetes_only_and_forwarded_only_claims():
    """Fails if README.md again says portdeck is Kubernetes only or sends only to a forward."""
    flat = " ".join(README.split())
    for phrase in ("Kubernetes backend APIs", "except to the forwarded service"):
        assert phrase not in flat


def test_the_readme_says_kubectl_is_needed_only_for_kubernetes_services():
    """Fails if README.md's Requirements stops limiting kubectl to Kubernetes services."""
    requirements = " ".join(_section(README, "Requirements and install").split())
    assert "needed only for Kubernetes services" in requirements
    assert "portdeck runs no `kubectl` for a URL service" in requirements


def test_the_readme_states_the_deny_list_limit():
    """Fails if README.md stops saying the deny-list guards only what portdeck starts."""
    limits = " ".join(_section(README, "Safety model and its limits").split())
    assert f"{DENY_LIMIT}: {DENY_URL}" in limits


def test_the_readme_states_redirects_certificates_and_credentials():
    """Fails if README.md drops the redirect, certificate and credential guard, or the code does."""
    limits = " ".join(_section(README, "Safety model and its limits").split())
    assert OUTBOUND_GUARDS in limits
    assert {"cookie", TOKEN_HEADER} <= REQUEST_DROP


DASHBOARD = "Managing services from the dashboard"
DASHBOARD_STEPS = (
    "Choose a source",
    "List or check",
    "Tick and add",
    "Choose access and confirm it",
    "Edit",
    "Remove",
    "Where backups are kept",
    "Restore a backup",
)
ADDRESS_NO_DENY = "An address has no deny list behind its access choice"
CLUSTERS_IN_SETTINGS = "The list of clusters the page may list from stays in the settings file"
RESTORE_COPY = "cp ~/.config/portdeck/services.toml.1.bak ~/.config/portdeck/services.toml"


def _dashboard() -> str:
    """The dashboard walkthrough section of SETUP.md, whitespace collapsed."""
    return " ".join(_section(SETUP, DASHBOARD).split())


def test_setup_walks_through_each_dashboard_step_in_order():
    """Fails if SETUP.md drops, repeats, renames or reorders a dashboard walkthrough step."""
    assert SETUP.count(f"\n## {DASHBOARD}\n") == 1
    steps = [line for line in _section(SETUP, DASHBOARD).splitlines() if line[:1].isdigit()]
    assert [s.split("**")[1] for s in steps] == list(DASHBOARD_STEPS)
    assert [s.split(".", 1)[0] for s in steps] == [str(i) for i in range(1, 9)]


def test_the_walkthrough_uses_the_page_labels():
    """Fails if a label in the walkthrough differs from the one the page shows."""
    flat = _dashboard()
    labels = [
        TAB_DISCOVERY_LABEL,
        SOURCE_LABEL,
        *SOURCE_LABELS.values(),
        "list",
        ADDRESS_LIST_LINES_LABEL,
        ADDRESS_LIST_CHECK_LABEL,
        ADDRESS_LIST_PORTS_LABEL,
        BATCH_SELECT_ALL,
        PRESS_ADD_LABEL.replace("{n}", "<n>"),
        ADDRESS_LIST_ADD_LABEL.replace("{n}", "<n>"),
        "preview",
        "add",
        ACCESS_LABEL,
        ACCESS_READ_ONLY,
        ACCESS_READ_WRITE,
        WRITE_CONFIRM_LABEL,
        EDIT_LABEL,
        "save",
        REMOVE_LABEL,
        REMOVE_CONFIRM_LABEL + "<name>",
        REMOVE_CANCEL_LABEL,
    ]
    assert [label for label in labels if f"`{label}`" not in flat] == []
    assert f"`{EDIT_DONE}<name>{EDIT_SAVED_AS}<file>.<n>.bak`" in flat


def test_the_walkthrough_says_where_backups_are_kept_and_how_to_restore():
    """Fails if the walkthrough misstates where backups are kept or how to restore one."""
    flat = _dashboard()
    backups = flat.split("**Where backups are kept**", 1)[1]
    backups = backups.split("**Restore a backup**", 1)[0]
    assert "owner-only beside it as `<file>.<n>.bak`" in backups
    assert "Adding appends to the file and keeps no copy." in backups
    restore = flat.split("**Restore a backup**", 1)[1]
    assert "The page has no restore control." in restore
    assert f"`{RESTORE_COPY}`" in restore
    assert RESTORE_COPY == f"cp {DEFAULT_REGISTRY}.1.bak {DEFAULT_REGISTRY}"


def test_the_walkthrough_states_both_limits():
    """Fails if the walkthrough drops the address deny-list limit or the cluster-list limit."""
    flat = _dashboard()
    assert f"{ADDRESS_NO_DENY}: `PORTDECK_CONTEXT_DENY`" in flat
    assert f"{CLUSTERS_IN_SETTINGS}: `PORTDECK_DISCOVERY_CONTEXTS`" in flat
    assert {"PORTDECK_CONTEXT_DENY", "PORTDECK_DISCOVERY_CONTEXTS"} <= _settings_read()


def test_setup_no_longer_sends_the_reader_to_the_file_by_hand():
    """Fails if a hand-edit instruction returns or a pointer to the walkthrough is lost."""
    flat = " ".join(SETUP.split())
    assert "so add it to the file by hand" not in flat
    assert "To change keys of one entry or remove one entry in place, run" not in flat
    services = " ".join(_section(SETUP, "The services file").split())
    assert services.count(f'(see "{DASHBOARD}")') == 2
    assert "editing the file by hand is only a fallback" in _dashboard()


def test_setup_says_the_command_line_and_the_page_form_rename():
    """Fails if SETUP.md loses either way of renaming or asks for a hand edit."""
    services = " ".join(_section(SETUP, "The services file").split())
    assert "`name=<new name>` renames the service from the command line" in services
    assert "The page's edit form renames a service too" in services
    assert "A rename, a key" not in services
    assert "The page's edit form and `portdeck edit` both rename a service" in _dashboard()
    assert "such as a rename" not in _dashboard()


INSTALL_LINE = "uv tool install portdeck"
STAND_IN = "uvx python -m http.server 9100 --bind 127.0.0.1"
DEMO_UP = "PORTDECK_REGISTRY=services.toml portdeck up"
DEMO_STEPS = (
    f"```sh\n{INSTALL_LINE}\n```",
    "```sh\nmkdir portdeck-demo\ncd portdeck-demo\n```",
    "`openapi.json` describes",
    "`hello.json` is the answer",
    "`services.toml` tells portdeck",
    f"```sh\n{STAND_IN}\n```",
    f"```sh\n{DEMO_UP}\n```",
    "Open the address `portdeck up` prints",
    f"press `{FREE_LABEL}`, type `/hello.json` as the `path` and press `{FREE_SEND}`",
)
CONTRIBUTOR_TEXTS = ("uv sync", "uv run", "git clone", "pytest", "ruff", ".env.example")


def _blocks(text: str, language: str) -> list[str]:
    """The body of each fenced block of one language, in order."""
    return re.findall(rf"^```{language}\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)


def _shown_commands(text: str) -> list[list[str]]:
    """The arguments of each portdeck command in a document's shell blocks and code spans."""
    lines = [line for block in _blocks(text, "sh") for line in block.splitlines()]
    in_blocks = [re.fullmatch(r"(?:[A-Z_]+=\S+ )*portdeck (.+)", line) for line in lines]
    return [shlex.split(m[1]) for m in in_blocks if m] + _path_commands(text, "portdeck")


def test_the_readme_opens_with_what_portdeck_is_who_it_suits_and_the_picture():
    """Fails if anything but two plain sentences on what portdeck is, one paragraph on who it suits
    and the picture, in that order, stands between README.md's header and its first section."""
    header, opening, suits, picture, rest = README.split("\n\n", 4)
    assert header.startswith('<div align="center">\n')
    assert opening.startswith("portdeck is ")
    assert len(re.findall(r"\.(?:\s|$)", opening)) == 2
    assert "`" not in opening
    assert suits.startswith("It suits ")
    assert picture.startswith("![")
    assert rest.startswith(f"{README_HEADINGS[0]}\n")


def test_the_readme_demo_steps_come_in_order():
    """Fails if a demo step, from the install line to sending a request, is lost or moved."""
    assert [step for step in DEMO_STEPS if README.count(step) != 1] == []
    places = [README.index(step) for step in DEMO_STEPS]
    assert places == sorted(places)


def test_the_parser_accepts_every_command_the_readme_shows():
    """Fails if README.md or SETUP.md's command list shows a command the parser refuses."""
    shown = _shown_commands(README)
    assert shown[0] == ["up"]
    listed = _shown_commands(_section(SETUP, "Commands"))
    assert {args[0] for args in listed} == set(_commands())
    for args in shown + listed:
        assert cli._build_parser().parse_args(args).command == args[0]


def test_the_readme_demo_files_fit_together(tmp_path):
    """Fails if the demo's services file does not load or its files and stand-in disagree."""
    demo = _section(README, "Quick start")
    (services_file,) = _blocks(demo, "toml")
    document, answer = (json.loads(block) for block in _blocks(demo, "json"))
    path = tmp_path / "services.toml"
    path.write_text(services_file)
    (service,) = load_registry(path)
    *_, port, bind, host = shlex.split(STAND_IN)
    assert (bind, host) == ("--bind", "127.0.0.1")
    assert service.address == f"http://{host}:{port}"
    assert service.openapi_path == "/openapi.json"
    assert service.read_only is True
    assert "openapi" in document
    assert {name: list(methods) for name, methods in document["paths"].items()} == {
        "/hello.json": ["get"]
    }
    assert answer == {"message": "Hello from the demo service"}
    assert f"The `{service.name}` row shows `{ADDRESS_ANSWERING}`" in demo


def test_the_readme_shows_no_contributor_command():
    """Fails if README.md shows a command or file that needs a copy of the repository."""
    assert [text for text in CONTRIBUTOR_TEXTS if text in README] == []


def test_the_readme_links_to_the_installed_path():
    """Fails if README.md stops linking to SETUP.md's installed path, or that heading is gone."""
    links = re.findall(r"\]\(([^)#]+)#([^)]+)\)", _section(README, "Use your own services"))
    assert links[0] == (SETUP_ADDRESS, INSTALLED.lower().replace(" ", "-"))
    assert (ROOT / links[0][0].removeprefix(f"{DECLARED_HOME}/blob/{BRANCH}/")).is_file()
    assert SETUP.count(f"\n## {INSTALLED}\n") == 1
