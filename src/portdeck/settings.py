"""Settings read from the environment and the per-user settings file; every one is optional.

An invalid value raises SettingsError carrying one readable line; callers turn it into a
deliberate exit, never a traceback.
"""

import fnmatch
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 8790
DEFAULT_REGISTRY = Path("~/.config/portdeck/services.toml")
SWITCH_ON = ("1", "true", "on", "yes")
SWITCH_OFF = ("0", "false", "off", "no")
STEADY_OFF = tuple(word for word in SWITCH_OFF if not word.isdigit())
DEFAULT_STEADY = 60
USER_FILE = Path("~/.config/portdeck/settings.env")
LOCAL_READ = "read"
EXPORT_WORD = "export"
QUOTES = ("\"", "'")
NO_FILE_LINE = "local settings file not found"
SOURCE_LINE = "local settings file {path} {result}"
LOCAL_OVERRIDDEN = LOCAL_READ + " ({count} overridden by environment)"


class SettingsError(ValueError):
    """A setting is present but unusable; str(error) is the one line to show."""


@dataclass(frozen=True)
class Settings:
    port: int
    registry_path: Path
    context_deny: tuple[str, ...] = ()
    page_forward: bool = True
    forward_steady: int | None = DEFAULT_STEADY
    page_add_service: bool = True
    discovery_contexts: tuple[str, ...] = ()
    up_defer_forward: bool = True
    page_discovery: bool = True
    refuse_not_forwarded: bool = True
    up_end_leftovers: bool = True


def _port(raw: str) -> int:
    if not raw.strip():
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        raise SettingsError(f"PORTDECK_PORT must be a whole number, got {raw!r}") from None
    if not 1024 <= port <= 65535:
        raise SettingsError(f"PORTDECK_PORT must be between 1024 and 65535, got {port}")
    return port


def _context_deny(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    patterns = tuple(p.strip() for p in raw.split(","))
    for pattern in patterns:
        if not pattern:
            raise SettingsError(f"PORTDECK_CONTEXT_DENY has an empty pattern, got {raw!r}")
        if pattern.rfind("[") > pattern.rfind("]"):
            raise SettingsError(f"PORTDECK_CONTEXT_DENY pattern {pattern!r} has an unclosed '['")
    return patterns


def _discovery_contexts(raw: str) -> tuple[str, ...]:
    """Exact context names the service listing may use; blank means none."""
    if not raw.strip():
        return ()
    names = tuple(n.strip() for n in raw.split(","))
    if "" in names:
        raise SettingsError(f"PORTDECK_DISCOVERY_CONTEXTS has an empty context name, got {raw!r}")
    return names


def _switch(key: str, raw: str, blank: bool = False) -> bool:
    """An on/off setting: blank means `blank` (off unless given), a SWITCH_OFF word is off,
    a SWITCH_ON word is on, any case."""
    value = raw.strip().lower()
    if not value:
        return blank
    if value in SWITCH_OFF:
        return False
    if value in SWITCH_ON:
        return True
    raise SettingsError(
        f"{key} must be one of {', '.join(SWITCH_ON + SWITCH_OFF)} or blank, got {raw!r}"
    )


def _steady(raw: str) -> int | None:
    """Seconds a forward must stay up before its attempt count goes back to zero; blank is
    DEFAULT_STEADY, a STEADY_OFF word (any case) is off."""
    value = raw.strip()
    if not value:
        return DEFAULT_STEADY
    if value.lower() in STEADY_OFF:
        return None
    try:
        seconds = int(raw)
    except ValueError:
        raise SettingsError(
            f"PORTDECK_FORWARD_STEADY_SECONDS must be a whole number of seconds or one of "
            f"{', '.join(STEADY_OFF)}, got {raw!r}"
        ) from None
    if seconds < 1:
        raise SettingsError(f"PORTDECK_FORWARD_STEADY_SECONDS must be at least 1, got {seconds}")
    return seconds


def denied_pattern(context: str, patterns: tuple[str, ...]) -> str | None:
    """The first deny pattern the context matches, case-sensitively on every OS, or None."""
    for pattern in patterns:
        if fnmatch.fnmatchcase(context, pattern):
            return pattern
    return None


def load_settings(env: Mapping[str, str]) -> Settings:
    """Resolve settings from `env`; a blank value means the default. A blank
    PORTDECK_UP_DEFER_FORWARD takes PORTDECK_PAGE_FORWARD's resolved value."""
    registry = env.get("PORTDECK_REGISTRY", "").strip()
    page_forward = _switch(
        "PORTDECK_PAGE_FORWARD",
        env.get("PORTDECK_PAGE_FORWARD", ""),
        blank=True,
    )
    return Settings(
        port=_port(env.get("PORTDECK_PORT", "")),
        registry_path=Path(registry).expanduser() if registry else DEFAULT_REGISTRY.expanduser(),
        context_deny=_context_deny(env.get("PORTDECK_CONTEXT_DENY", "")),
        page_forward=page_forward,
        forward_steady=_steady(env.get("PORTDECK_FORWARD_STEADY_SECONDS", "")),
        page_add_service=_switch(
            "PORTDECK_PAGE_ADD_SERVICE",
            env.get("PORTDECK_PAGE_ADD_SERVICE", ""),
            blank=True,
        ),
        discovery_contexts=_discovery_contexts(env.get("PORTDECK_DISCOVERY_CONTEXTS", "")),
        up_defer_forward=_switch(
            "PORTDECK_UP_DEFER_FORWARD",
            env.get("PORTDECK_UP_DEFER_FORWARD", ""),
            blank=page_forward,
        ),
        page_discovery=_switch(
            "PORTDECK_PAGE_DISCOVERY",
            env.get("PORTDECK_PAGE_DISCOVERY", ""),
            blank=True,
        ),
        refuse_not_forwarded=_switch(
            "PORTDECK_REFUSE_NOT_FORWARDED",
            env.get("PORTDECK_REFUSE_NOT_FORWARDED", ""),
            blank=True,
        ),
        up_end_leftovers=_switch(
            "PORTDECK_UP_END_LEFTOVERS",
            env.get("PORTDECK_UP_END_LEFTOVERS", ""),
            blank=True,
        ),
    )


def _local_pairs(text: str, path: Path) -> Iterator[tuple[int, str, str]]:
    """Each KEY=VALUE line of the settings text `text` as (line number, key, value); `path` names
    the file in a refusal."""
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, raw = stripped.partition("=")
        key = key.strip()
        words = key.split()
        if len(words) == 2 and words[0] == EXPORT_WORD:
            key = words[1]
        if not sep or not key.isidentifier():
            raise SettingsError(f"local settings file {path} line {number} is not KEY=VALUE")
        value = raw.strip()
        if value.startswith("#"):
            value = ""
        cuts = [i for i in (value.find(" #"), value.find("\t#")) if i != -1]
        value = value[: min(cuts)].rstrip() if cuts else value
        if value[:1] in QUOTES:
            if len(value) < 2 or value[-1] != value[0]:
                raise SettingsError(f"local settings file {path} line {number} is not KEY=VALUE")
            value = value[1:-1]
        yield number, key, value


def _local_lookup(path: Path) -> tuple[bool, dict[str, str]]:
    """Whether `path` was found, and its KEY=VALUE lines; a missing file is (False, {})."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, {}
    except UnicodeDecodeError:
        raise SettingsError(f"local settings file {path} is not UTF-8 text") from None
    except OSError as error:
        raise SettingsError(f"cannot read local settings file {path}: {error.strerror}") from None
    return True, {key: value for _, key, value in _local_pairs(text, path)}


def _local_values(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of the local settings file; a missing file is empty. Blank and `#` lines are
    skipped; a value starting with `#` is blank and ` #`/`\t#` starts a trailing comment."""
    return _local_lookup(path)[1]


def _settings_file() -> tuple[Path, bool, dict[str, str]]:
    """The settings file in use: its path, whether it was found, and its KEY=VALUE lines."""
    path = USER_FILE.expanduser()
    return path, *_local_lookup(path)


def current_discovery_contexts(
    env: Mapping[str, str], in_force: tuple[str, ...]
) -> tuple[str, ...]:
    """The allow list as the settings file has it now, `env` winning. A missing or unreadable
    file, or an invalid line or list, keeps `in_force`; a file read with the list blank or absent
    gives ()."""
    try:
        _, found, layered = _settings_file()
        if not found:
            return in_force
        layered.update({key: value for key, value in env.items() if value.strip()})
        return _discovery_contexts(layered.get("PORTDECK_DISCOVERY_CONTEXTS", ""))
    except SettingsError:
        return in_force


def resolve_settings(
    env: Mapping[str, str],
    report: Callable[[str], None] | None = None,
    report_missing: bool = False,
) -> Settings:
    """Settings from one settings file layered under `env`: a non-blank `env` value wins, and a
    blank one never cancels the file's value. Every command resolves its settings here. The file is
    USER_FILE, home expanded at call time. Before the values are parsed, `report`, if given, gets
    one line: the absolute path of the file read, followed by LOCAL_OVERRIDDEN's count when a
    non-blank `env` value overrides one or more of the file's keys. When the file is missing it gets
    NO_FILE_LINE if `report_missing`, else nothing."""
    path, found, layered = _settings_file()
    overridden = sum(1 for key in layered if env.get(key, "").strip())
    if report is not None:
        if found:
            result = LOCAL_OVERRIDDEN.format(count=overridden) if overridden else LOCAL_READ
            report(SOURCE_LINE.format(path=path.absolute(), result=result))
        elif report_missing:
            report(NO_FILE_LINE)
    layered.update({key: value for key, value in env.items() if value.strip()})
    return load_settings(layered)
