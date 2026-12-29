"""Change keys of, or cut, one named [[services]] entry: a pure preview over the file bytes, then a
guarded apply that saves an owner-only copy and replaces the file in one step.

Validation is the loader's own (registry._service and registry.parse_registry); only the one
entry's lines change."""

import contextlib
import hashlib
import itertools
import json
import os
import stat
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from portdeck.registry import (
    ADDRESS,
    CALL_WAIT,
    DEFAULT_HEADER,
    DEFAULT_HEADER_ENV,
    FIELDS,
    KUBERNETES_KEYS,
    OPENAPI_FILE,
    TRUSTED_CERTIFICATE_FILE,
    RegistryError,
    _service,
    parse_registry,
)
from portdeck.writer import (
    _WRITE,
    REFUSED_CHANGED,
    REFUSED_INVALID,
    REFUSED_PROOF,
    WRITE_UNCONFIRMED,
    _toml_text,
)

REFUSED_UNKNOWN = "unknown"
REFUSED_UNCONFIRMED = "unconfirmed"

KINDS = {key: kind for key, _, kind in FIELDS} | {
    OPENAPI_FILE: "text", ADDRESS: "text", DEFAULT_HEADER: "text", DEFAULT_HEADER_ENV: "text",
    TRUSTED_CERTIFICATE_FILE: "text", CALL_WAIT: "seconds",
}


class RewriteRefused(ValueError):
    """Nothing was written; str(error) is the one line to show, reason one REFUSED_* value."""

    def __init__(self, line: str, reason: str = REFUSED_INVALID):
        super().__init__(line)
        self.reason = reason


@dataclass(frozen=True)
class Change:
    """Set each key in values on the entry named name; each key must already be set there."""

    name: str
    values: Mapping[str, object]


@dataclass(frozen=True)
class Cut:
    """Remove the entry named name."""

    name: str


@dataclass(frozen=True)
class Rewrite:
    """text: the entry's new text for a Change, its outgoing text for a Cut; data: the whole new
    file; proof: what apply needs to write exactly this."""

    text: str
    data: bytes
    proof: str


def read_services(path: Path) -> bytes:
    """The services file's bytes, or RewriteRefused in one line."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise RewriteRefused(f"services file not found: {path}") from None
    except OSError as error:
        raise RewriteRefused(f"cannot read services file {path}: {error.strerror}") from None


def preview(data: bytes, path: Path, request: Change | Cut, confirmed: object = False) -> Rewrite:
    """The rewrite `request` makes of the services file bytes `data` read from `path`; reads and
    writes nothing. Raises RewriteRefused in one line. A Change setting readOnly false needs
    confirmed True."""
    name = request.name
    try:
        current = parse_registry(data, path)
    except RegistryError as error:
        raise RewriteRefused(str(error)) from None
    names = [s.name for s in current]
    if name not in names:
        raise RewriteRefused(
            f"service {name}: not in the services file; nothing was changed", REFUSED_UNKNOWN
        )
    index = names.index(name)
    text = data.decode("utf-8")
    parts = text.split("\n")
    pieces = [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    layout = (
        f"service {name}: the services file is laid out in a way this command cannot rewrite "
        "safely; nothing was changed"
    )
    heads = [
        i
        for i, piece in enumerate(pieces)
        if piece.removesuffix("\n").removesuffix("\r") == "[[services]]"
    ]
    if len(heads) != len(current):
        raise RewriteRefused(layout)
    start = heads[index]
    stop = heads[index + 1] if index + 1 < len(heads) else len(pieces)
    keyed: dict[str, int] = {}
    for i in range(start + 1, stop):
        body = pieces[i].strip()
        if body == "" or body.startswith("#"):
            continue
        try:
            keys = list(tomllib.loads(pieces[i]))
        except tomllib.TOMLDecodeError:
            keys = []
        if len(keys) != 1 or keys[0] not in KINDS or keys[0] in keyed:
            raise RewriteRefused(
                f"service {name}: its entry is spread over lines this command cannot rewrite "
                "safely; nothing was changed"
            )
        keyed[keys[0]] = i
    if "name" not in keyed or tomllib.loads(pieces[keyed["name"]])["name"] != name:
        raise RewriteRefused(layout)
    last = max(keyed.values())
    new = list(pieces)
    if type(request) is Change:
        values = dict(request.values)
        if not values:
            raise RewriteRefused(
                f"service {name}: give at least one KEY=VALUE to change; nothing was changed"
            )
        if values.get("readOnly") is False and confirmed is not True:
            raise RewriteRefused(f"service {name}: {WRITE_UNCONFIRMED}", REFUSED_UNCONFIRMED)
        addressed = current[index].address is not None
        for key in sorted(values):
            if key not in KINDS:
                raise RewriteRefused(
                    f"service {name}: {key!r} is not a services-file key; nothing was changed"
                )
            if (addressed and key in KUBERNETES_KEYS) or (not addressed and key == ADDRESS):
                raise RewriteRefused(
                    f"service {name}: {key} would change the entry's kind; nothing was changed"
                )
            if key not in keyed:
                raise RewriteRefused(
                    f"service {name}: {key} is not set in this entry and adding a key is not "
                    "supported; nothing was changed"
                )
        table = tomllib.loads(text)["services"][index]
        try:
            expected = _service(index, {**table, **values}, path.parent)
        except RegistryError as error:
            raise RewriteRefused(str(error)) from None
        for key, value in values.items():
            if type(value) is bool:
                rendered = "true" if value else "false"
            elif type(value) is int:
                rendered = str(value)
            else:
                rendered = _toml_text(value)
            piece = pieces[keyed[key]]
            if key == "name":
                head, equals, tail = piece.partition("=")
                old = _toml_text(name) if tail.lstrip().startswith('"') else f"'{name}'"
                new[keyed[key]] = head + equals + tail.replace(old, rendered, 1)
                continue
            ending = piece[len(piece.removesuffix("\n").removesuffix("\r")) :]
            new[keyed[key]] = f"{key} = {rendered}{ending}"
        shown = "".join(new[start : last + 1])
        want = (*current[:index], expected, *current[index + 1 :])
        canonical = ["change", name, sorted(values.items())]
    else:
        end = last + 1
        while end < stop and pieces[end].strip() == "":
            end += 1
        shown = "".join(pieces[start:end])
        del new[start:end]
        want = (*current[:index], *current[index + 1 :])
        canonical = ["cut", name]
    try:
        out = "".join(new).encode("utf-8")
    except UnicodeEncodeError:
        raise RewriteRefused(
            f"service {name}: a value must be valid Unicode; nothing was changed"
        ) from None
    try:
        loaded = parse_registry(out, path)
    except RegistryError as error:
        raise RewriteRefused(str(error)) from None
    if loaded != want:
        raise RewriteRefused(
            f"service {name}: the rewritten file does not load as the same services with only "
            "this entry changed or removed; nothing was changed"
        )
    request_part = json.dumps(canonical, ensure_ascii=True).encode("ascii")
    return Rewrite(
        shown,
        out,
        f"{hashlib.sha256(data).hexdigest()}:{hashlib.sha256(request_part).hexdigest()}",
    )


def save_and_replace(path: Path, old: bytes, new: bytes, what: str) -> Path:
    """Saves `old`, the bytes of the file at `path`, owner-only as <file>.<n>.bak and returns that
    copy's path, after replacing the file with `new` in one step under its own access mode; `what`
    names the file in a refusal. Raises RewriteRefused, writing nothing."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        for number in itertools.count(1):
            copy = path.with_name(f"{path.name}.{number}.bak")
            try:
                fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            break
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as file:
                file.write(old)
                file.flush()
                os.fsync(file.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                copy.unlink()
            raise
    except OSError as error:
        raise RewriteRefused(
            f"cannot save a copy of the {what} in {path.parent}: {error.strerror}; "
            "nothing was written"
        ) from None
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "wb") as file:
            os.fchmod(file.fileno(), mode)
            file.write(new)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except OSError as error:
        for leftover in (temp, copy):
            if leftover is not None:
                with contextlib.suppress(OSError):
                    os.unlink(leftover)
        raise RewriteRefused(
            f"cannot replace the {what} {path}: {error.strerror}; nothing was written"
        ) from None
    return copy


def apply(path: Path, request: Change | Cut, proof: object, confirmed: object = False) -> Path:
    """Writes the rewrite `request` makes of the services file at `path` when `proof` is its
    preview's proof over the file as it is now; first saves the earlier bytes owner-only as
    <file>.<n>.bak and returns that copy's path. Raises RewriteRefused, writing nothing."""
    with _WRITE:
        data = read_services(path)
        file_part = proof.partition(":")[0] if type(proof) is str else ""
        if file_part != hashlib.sha256(data).hexdigest():
            raise RewriteRefused(
                f"the services file {path} changed since the preview; preview it again; "
                "nothing was written",
                REFUSED_CHANGED,
            )
        shown = preview(data, path, request, confirmed)
        if proof != shown.proof:
            raise RewriteRefused(
                "the proof does not match this request; preview it again; nothing was written",
                REFUSED_PROOF,
            )
        return save_and_replace(path, data, shown.data, "services file")
