"""One forwarding run per services file: `up` and `forward` hold an exclusive flock beside it."""

import fcntl
import json
import os
from collections.abc import Iterable, Sequence
from pathlib import Path

HELD = "services file {services} is claimed by another up or forward run"
HELD_BY = HELD + " (pid {pid})"
HELD_BY_DASHBOARD = HELD + " (pid {pid}, dashboard port {port})"
REPLACED = "cannot claim services file {services}: its claim file was replaced while claiming"
TAKE_ATTEMPTS = 3


class ClaimError(RuntimeError):
    """The claim cannot be taken; str(error) is the one line to show."""


def claim_path(services: Path) -> Path:
    """The claim file for `services`: beside its resolved path, so two spellings share one."""
    resolved = services.resolve()
    return resolved.with_name(f".{resolved.name}.claim")


def holder_path(services: Path) -> Path:
    """The holder file for `services`: beside its resolved path, like the claim file."""
    resolved = services.resolve()
    return resolved.with_name(f".{resolved.name}.holder")


def mark(services: Path, port: int | None) -> None:
    """Records this process, and its dashboard port if any, as the claim's holder. Advisory: a
    file that cannot be written is left as it is."""
    entry = {"pid": os.getpid()} if port is None else {"pid": os.getpid(), "port": port}
    data = (json.dumps(entry) + "\n").encode()
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(holder_path(services), flags, 0o600)
    except OSError:
        return
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data)
    except OSError:
        pass
    finally:
        os.close(fd)


def unmark(services: Path) -> None:
    """Removes the holder file; called while the claim is still held, before release."""
    try:
        os.unlink(holder_path(services))
    except OSError:
        pass


def holder(services: Path) -> tuple[int, int | None] | None:
    """The recorded holder as (pid, port or None); None when the file is missing, unreadable or
    malformed."""
    try:
        fd = os.open(holder_path(services), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        data = os.read(fd, 4096)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        entry = json.loads(data)
    except ValueError:
        return None
    if type(entry) is not dict:
        return None
    pid, port = entry.get("pid"), entry.get("port")
    if not (type(pid) is int and pid > 1):
        return None
    if port is not None and not (type(port) is int and 1 <= port <= 65535):
        return None
    return pid, port


def _held(services: Path) -> str:
    """The refusal line, naming the recorded holder when there is one."""
    found = holder(services)
    if found is None:
        return HELD.format(services=services)
    pid, port = found
    if port is None:
        return HELD_BY.format(services=services, pid=pid)
    return HELD_BY_DASHBOARD.format(services=services, pid=pid, port=port)


def _same_file(fd: int, path: Path) -> bool:
    """True when `path` still names the file open on `fd`, compared by device and inode."""
    try:
        named = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    held = os.fstat(fd)
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


def take(services: Path) -> int:
    """Holds the claim on `services` and returns its descriptor; ClaimError if held or unusable.
    After locking it checks that the claim path still names the locked file, and tries again at
    most TAKE_ATTEMPTS times."""
    path = claim_path(services)
    for _ in range(TAKE_ATTEMPTS):
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise ClaimError(f"cannot claim services file {services}: {error.strerror}") from None
        try:
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise ClaimError(_held(services)) from None
        except OSError as error:
            os.close(fd)
            raise ClaimError(f"cannot claim services file {services}: {error.strerror}") from None
        if _same_file(fd, path):
            return fd
        os.close(fd)
    raise ClaimError(REPLACED.format(services=services))


def record(fd: int, forwards: Iterable[tuple[int, Sequence[str]]]) -> None:
    """Rewrites the held claim file in place: one JSON line per live forward, sorted by pid."""
    lines = sorted(forwards, key=lambda forward: forward[0])
    data = "".join(json.dumps({"pid": pid, "argv": list(argv)}) + "\n" for pid, argv in lines)
    encoded = data.encode()
    os.pwrite(fd, encoded, 0)
    os.ftruncate(fd, len(encoded))


def recorded(fd: int) -> list[tuple[int, list[str]]]:
    """The forwards the held claim file records, in file order. A line that is not a JSON object
    whose pid is an int above 1 and whose argv is a non-empty list of str is skipped."""
    data = os.pread(fd, os.fstat(fd).st_size, 0).decode("utf-8", errors="replace")
    forwards = []
    for line in data.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if type(entry) is not dict:
            continue
        pid, argv = entry.get("pid"), entry.get("argv")
        if (
            type(pid) is int
            and pid > 1
            and type(argv) is list
            and argv
            and all(type(a) is str for a in argv)
        ):
            forwards.append((pid, argv))
    return forwards


def remove(services: Path, fd: int) -> None:
    """Unlinks the held claim file when it records no forward and its path still names it;
    called while the claim is still held, after unmark and before release. Advisory: a file
    that cannot be removed is left as it is."""
    try:
        if recorded(fd) or not _same_file(fd, claim_path(services)):
            return
        os.unlink(claim_path(services))
    except OSError:
        pass


def release(fd: int) -> None:
    """Gives the claim up by closing it; the file stays for the next run."""
    os.close(fd)
