"""One-key change of the per-user settings file: a preview that writes nothing, then a guarded
write. The keys, line format and value rules are the loader's own."""

import contextlib
import hashlib
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from portdeck import settings
from portdeck.services_rewrite import (
    REFUSED_CHANGED,
    REFUSED_PROOF,
    RewriteRefused,
    save_and_replace,
)
from portdeck.settings import SettingsError, _discovery_contexts, _local_pairs, load_settings

DISCOVERY_KEY = "PORTDECK_DISCOVERY_CONTEXTS"
SET_OVERRIDDEN = "the environment variable {key} is set and wins over the file's value"
FILE_MISSING = "missing"
_APPLY = threading.Lock()


@dataclass(frozen=True)
class SettingChange:
    """A previewed change of one key: the file's bytes before and after, and the changed line."""

    path: Path
    key: str
    before: bytes | None  # None: file missing
    after: bytes
    old_line: str | None  # None: no line sets the key
    new_line: str

    @property
    def proof(self) -> str:
        """The SHA-256 of the file before (FILE_MISSING when there was none) and after."""
        before = FILE_MISSING if self.before is None else hashlib.sha256(self.before).hexdigest()
        return f"{before}:{hashlib.sha256(self.after).hexdigest()}"


def known_keys() -> tuple[str, ...]:
    """The keys load_settings asks for, in the order it asks."""
    asked: list[str] = []

    class Asked(dict):
        def get(self, key, default=None):
            """Records `key` and answers as if it were not set."""
            asked.append(key)
            return default

    load_settings(Asked())
    return tuple(asked)


def _file_bytes(path: Path) -> bytes | None:
    """The bytes of the file at `path`, or None when it is missing."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise SettingsError(
            f"cannot read local settings file {path}: {error.strerror}"
        ) from None


def _decoded(before: bytes | None, path: Path) -> str:
    """The settings file's text; a missing file is empty text."""
    try:
        return (before or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise SettingsError(f"local settings file {path} is not UTF-8 text") from None


def _written_value(key: str, value: str, path: Path) -> str:
    """`value` as written on the key's line: bare, else quoted, so that it reads back exactly."""
    for form in (value, f'"{value}"', f"'{value}'"):
        with contextlib.suppress(SettingsError):
            if list(_local_pairs(f"{key}={form}", path)) == [(1, key, value)]:
                return form
    raise SettingsError(
        f"{key} value {value!r} cannot be written on one settings file line; nothing was changed"
    )


def plan(pair: str) -> SettingChange:
    """The change `pair` (KEY=VALUE) makes of the per-user settings file; writes nothing."""
    key, sep, value = pair.partition("=")
    if not sep:
        raise SettingsError(f"{pair!r} is not KEY=VALUE; nothing was changed")
    if key not in known_keys():
        raise SettingsError(f"{key!r} is not a portdeck setting; nothing was changed")
    if not value.strip():
        raise SettingsError(
            f"{key} needs a value; resetting a setting is not supported; nothing was changed"
        )
    path = settings.USER_FILE.expanduser()
    before = _file_bytes(path)
    text = _decoded(before, path)
    lines = text.splitlines(keepends=True)
    numbers = [number for number, name, _ in _local_pairs(text, path) if name == key]
    written = _written_value(key, value, path)
    if numbers:
        # The loader keeps the last line that sets a key.
        at = numbers[-1] - 1
        old_line = lines[at].splitlines()[0]
        new_line = f"{old_line.partition('=')[0]}={written}"
        lines[at] = new_line + lines[at][len(old_line) :]
    else:
        old_line = None
        new_line = f"{key}={written}"
        ending = "\r\n" if "\r\n" in text else "\n"
        if text and not text.endswith(("\n", "\r")):
            lines.append(ending)
        lines.append(new_line + ending)
    changed = "".join(lines)
    load_settings({name: held for _, name, held in _local_pairs(changed, path)})
    try:
        after = changed.encode("utf-8")
    except UnicodeEncodeError:
        raise SettingsError(f"{key} value must be valid Unicode; nothing was changed") from None
    return SettingChange(path, key, before, after, old_line, new_line)


def plan_context(name: str) -> SettingChange:
    """Adds one exact context name to the end of the settings file's own discovery allow list;
    a name already there changes nothing; writes nothing."""
    try:
        single = _discovery_contexts(name) == (name,)
    except SettingsError:
        single = False
    if not single:
        raise SettingsError(
            "a context name that is blank, holds a comma or has a blank edge cannot go on the "
            "allow list; nothing was changed"
        )
    path = settings.USER_FILE.expanduser()
    before = _file_bytes(path)
    text = _decoded(before, path)
    pairs = list(_local_pairs(text, path))
    # The loader keeps the last line that sets a key.
    number, held = next(
        ((number, value) for number, key, value in reversed(pairs) if key == DISCOVERY_KEY),
        (0, ""),
    )
    names = _discovery_contexts(held)
    if name in names:
        line = text.splitlines()[number - 1]
        return SettingChange(path, DISCOVERY_KEY, before, before, line, line)
    change = plan(f"{DISCOVERY_KEY}={','.join((*names, name))}")
    if change.before != before:
        raise SettingsError(
            f"settings file {path} changed while it was read; preview again; nothing was changed"
        )
    return change


def write(change: SettingChange) -> Path | None:
    """Writes a planned change; returns the saved copy's path, or None when the file was created."""
    if _file_bytes(change.path) != change.before:
        raise SettingsError(
            f"settings file {change.path} changed since the preview; nothing was written"
        )
    target = Path(os.path.realpath(change.path))  # a symbolic link is written through
    if change.before is not None:
        return save_and_replace(target, change.before, change.after, "settings file")
    created = False
    try:
        missing = [d for d in (target.parent, *target.parent.parents) if not d.exists()]
        for directory in reversed(missing):
            directory.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(fd, "wb") as file:
            file.write(change.after)
            file.flush()
            os.fsync(file.fileno())
    except OSError as error:
        if created:
            with contextlib.suppress(OSError):
                target.unlink()
        raise SettingsError(
            f"cannot create settings file {target}: {error.strerror}; nothing was written"
        ) from None
    return None


def apply_context(name: str, proof: object) -> tuple[SettingChange, Path | None]:
    """Plans adding `name` again and writes it only with the preview's proof; returns the change
    and the saved copy's path, or None when the file was created or nothing changed."""
    with _APPLY:
        change = plan_context(name)
        file_part, sep, _ = proof.partition(":") if type(proof) is str else ("", "", "")
        if not sep:
            raise RewriteRefused(
                "a matching proof from the preview is needed; nothing was written", REFUSED_PROOF
            )
        if file_part != change.proof.partition(":")[0]:
            raise RewriteRefused(
                "the settings file changed since the preview; preview it again; "
                "nothing was written",
                REFUSED_CHANGED,
            )
        if proof != change.proof:
            raise RewriteRefused(
                "the proof does not match this request; preview it again; nothing was written",
                REFUSED_PROOF,
            )
        if change.after == change.before:
            return change, None
        return change, write(change)
