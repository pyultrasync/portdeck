"""The append-only services-file writer: new [[services]] entries, read-only by default, previewed, then appended.

Validation is the loader's own: the entry passes registry._service and the file with the entry
appended passes registry.parse_registry. Existing bytes are never rewritten; the only write is one
append at the end of the file.
"""

import hashlib
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from portdeck.registry import (
    ADDRESS,
    FIELDS,
    KUBERNETES_KEYS,
    OPENAPI_FILE,
    RegistryError,
    _address,
    _loopback_port,
    _service,
    parse_registry,
)

REFUSED_INVALID = "invalid"
REFUSED_PROOF = "proof"
REFUSED_CHANGED = "changed"
ENTRY_HEAD = "\n[[services]]\n"
PROPOSE_FROM = 18080
PROPOSE_LAST = 65535
_WRITE = threading.Lock()
WRITE_CONFIRM = "confirmWrite"
WRITE_UNCONFIRMED = (
    "readOnly = false needs confirmWrite true in the same request; nothing was written"
)


class AddRefused(ValueError):
    """Nothing was written; reason is one REFUSED_* value, str(error) the one line."""

    def __init__(self, reason: str, line: str):
        super().__init__(line)
        self.reason = reason


@dataclass(frozen=True)
class Preview:
    text: str
    proof: str


@dataclass(frozen=True)
class BatchPreview:
    """Each entry as planned (localPort filled in), its exact text, and one proof for them all."""

    entries: tuple[dict, ...]
    texts: tuple[str, ...]
    proof: str


def _toml_text(value: str) -> str:
    """A TOML basic string holding exactly `value`."""
    out = []
    for c in value:
        if c in ('"', "\\"):
            out.append("\\" + c)
        elif c < " " or c == "\x7f":
            out.append(f"\\u{ord(c):04X}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_access(entries: Iterable[Mapping[str, object]], confirmed: object) -> None:
    """AddRefused, writing nothing, when an entry sets readOnly false and confirmed is not True."""
    if confirmed is not True and any(entry.get("readOnly") is False for entry in entries):
        raise AddRefused(REFUSED_INVALID, WRITE_UNCONFIRMED)


def check_address_entry(label: str, entry: Mapping[str, object]) -> None:
    """RegistryError in one line when an address entry names a Kubernetes key or its address is
    not one the loader takes; shared by the one-entry and several-entries requests."""
    for key in KUBERNETES_KEYS:
        if key in entry:
            raise RegistryError(f"service {label}: address cannot be set together with {key}")
    _address(label, entry[ADDRESS])


def _plan(
    data: bytes, path: Path, entry: Mapping[str, object], confirmed: object = False
) -> Preview:
    """The entry text for the file bytes `data` and its proof, or AddRefused; writes nothing."""
    try:
        current = parse_registry(data, path)
        if ADDRESS in entry:
            name = entry.get("name")
            label = name if type(name) is str and name else f"services[{len(current)}]"
            check_address_entry(label, entry)
        for value in entry.values():
            if type(value) is str:
                try:
                    value.encode("utf-8")
                except UnicodeEncodeError:
                    raise RegistryError("an added service's text must be valid Unicode") from None
        check_access((entry,), confirmed)
        service = _service(len(current), {"readOnly": True, **entry}, path.parent)
        addressed = ADDRESS in entry
        keys = [
            OPENAPI_FILE if key == "openapiPath" and OPENAPI_FILE in entry else key
            for key, _, _ in FIELDS
            if (key != "openapiPath" or "openapiPath" in entry or OPENAPI_FILE in entry)
            and not (addressed and key in KUBERNETES_KEYS)
        ]
        if addressed:
            keys.insert(1, ADDRESS)
        lines = []
        for key in keys:
            value = entry.get(key)
            if key == "readOnly":
                rendered = "false" if entry.get("readOnly") is False else "true"
            elif type(value) is int:
                rendered = str(value)
            else:
                rendered = _toml_text(value)
            lines.append(f"{key} = {rendered}\n")
        text = ENTRY_HEAD + "".join(lines)
        added = text.encode("utf-8")
        loaded = parse_registry(data + added, path)
    except RegistryError as error:
        raise AddRefused(REFUSED_INVALID, str(error)) from None
    if loaded != (*current, service):
        raise AddRefused(REFUSED_INVALID, f"service {service.name}: the entry does not load as given")
    return Preview(text, f"{_digest(data)}:{_digest(added)}")


def _file_bytes(path: Path) -> bytes:
    """The services file's bytes, or AddRefused."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise AddRefused(REFUSED_INVALID, f"services file not found: {path}") from None
    except OSError as error:
        raise AddRefused(
            REFUSED_INVALID, f"cannot read services file {path}: {error.strerror}"
        ) from None


def preview(path: Path, entry: Mapping[str, object], confirmed: object = False) -> Preview:
    """The exact text add would append and its proof; reads the file, writes nothing."""
    return _plan(_file_bytes(path), path, entry, confirmed)


def _check_proof(want: str, proof: object) -> None:
    """AddRefused unless proof equals want; the text part is compared before the file part."""
    file_part, _, text_part = proof.partition(":") if type(proof) is str else ("", "", "")
    want_file, _, want_text = want.partition(":")
    if text_part != want_text:
        raise AddRefused(
            REFUSED_PROOF, "the proof does not match this entry; preview it again"
        )
    if file_part != want_file:
        raise AddRefused(
            REFUSED_CHANGED, "the services file changed since the preview; preview it again"
        )


def add(
    path: Path, entry: Mapping[str, object], proof: object, confirmed: object = False
) -> Preview:
    """Appends the previewed text when proof matches the file as it is now; otherwise writes nothing."""
    with _WRITE:
        try:
            file = path.open("r+b")
        except FileNotFoundError:
            raise AddRefused(REFUSED_INVALID, f"services file not found: {path}") from None
        except OSError as error:
            raise AddRefused(
                REFUSED_INVALID, f"cannot read services file {path}: {error.strerror}"
            ) from None
        with file:
            data = file.read()
            shown = _plan(data, path, entry, confirmed)
            _check_proof(shown.proof, proof)
            file.seek(0, os.SEEK_END)
            file.write(shown.text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
    return shown


def propose_port(used: set[int]) -> int:
    """The lowest port from PROPOSE_FROM up that is not in used; binds nothing."""
    port = PROPOSE_FROM
    while port in used:
        port += 1
    if port > PROPOSE_LAST:
        raise AddRefused(REFUSED_INVALID, "no free local port left to propose")
    return port


def _plan_all(
    data: bytes, path: Path, entries: list[dict], confirmed: object = False
) -> BatchPreview:
    """Each entry planned against the file bytes plus the entries before it, or AddRefused."""
    try:
        current = parse_registry(data, path)
    except RegistryError as error:
        raise AddRefused(REFUSED_INVALID, str(error)) from None
    used = (
        {s.local_port for s in current if s.local_port is not None}
        | {_loopback_port(s.address) for s in current if s.address is not None}
        | {e["localPort"] for e in entries if type(e.get("localPort")) is int}
    ) - {None}
    for entry in entries:
        if ADDRESS not in entry:
            continue
        try:
            port = _loopback_port(_address("entry", entry[ADDRESS]))
        except RegistryError:
            continue
        if port is not None:
            used.add(port)
    planned: list[dict] = []
    texts: list[str] = []
    for number, entry in enumerate(entries, 1):
        try:
            if ADDRESS not in entry and "localPort" not in entry:
                port = propose_port(used)
                used.add(port)
                entry = {**entry, "localPort": port}
            shown = _plan(data + "".join(texts).encode("utf-8"), path, entry, confirmed)
        except AddRefused as error:
            raise AddRefused(error.reason, f"entry {number}: {error}") from None
        planned.append(entry)
        texts.append(shown.text)
    added = "".join(texts).encode("utf-8")
    return BatchPreview(tuple(planned), tuple(texts), f"{_digest(data)}:{_digest(added)}")


def preview_all(path: Path, entries: list[dict], confirmed: object = False) -> BatchPreview:
    """Every entry's text, ports proposed, and one proof; reads the file, writes nothing."""
    return _plan_all(_file_bytes(path), path, entries, confirmed)


def add_all(
    path: Path, entries: list[dict], proof: object, confirmed: object = False
) -> BatchPreview:
    """Appends every previewed entry in one write when proof matches; any refusal writes nothing."""
    with _WRITE:
        try:
            file = path.open("r+b")
        except FileNotFoundError:
            raise AddRefused(REFUSED_INVALID, f"services file not found: {path}") from None
        except OSError as error:
            raise AddRefused(
                REFUSED_INVALID, f"cannot read services file {path}: {error.strerror}"
            ) from None
        with file:
            data = file.read()
            shown = _plan_all(data, path, entries, confirmed)
            _check_proof(shown.proof, proof)
            file.seek(0, os.SEEK_END)
            file.write("".join(shown.texts).encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
    return shown
