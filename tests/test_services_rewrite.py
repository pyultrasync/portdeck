"""The services-file rewrite: a pure preview of changing or cutting one entry, then a guarded apply
that keeps an owner-only copy. Invented names only; every file lives under tmp_path."""

import dataclasses
import errno
import hashlib
import os
import stat

import pytest

from portdeck import services_rewrite
from portdeck.registry import parse_registry
from portdeck.services_rewrite import Change, Cut, RewriteRefused, apply, preview
from portdeck.settings import denied_pattern

SERVICES_TOML = """\
# invented services for the rewrite tests

[[services]]
name = "demo-orders"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev" # the dev cluster
readOnly = true

# billing
[[services]]
name = "sample-billing"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/sample-billing"
# the billing port
remotePort = 8000
localPort = 18081
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true

[[services]]
name = "demo-ledger"
address = "http://127.0.0.1:19090"
openapiPath = "/openapi.json"
environment = "test"
readOnly = true
# end of file
"""

BILLING = """\
[[services]]
name = "sample-billing"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/sample-billing"
# the billing port
remotePort = 8000
localPort = 18081
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
"""

ONE_ENTRY = """\
[[services]]
name = "demo-orders"
context = "invented-ctx-east"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
"""


def _path(tmp_path):
    folder = tmp_path / "cfg"
    folder.mkdir()
    return folder / "services.toml"


def _written(tmp_path, text=SERVICES_TOML):
    path = _path(tmp_path)
    path.write_bytes(text.encode("utf-8"))
    return path


def test_preview_is_pure(tmp_path):
    """Fails if preview reads or writes anything on disk."""
    before = sorted(os.listdir(tmp_path))
    path = tmp_path / "absent" / "services.toml"
    shown = preview(SERVICES_TOML.encode(), path, Change("sample-billing", {"localPort": 19000}))
    assert isinstance(shown, services_rewrite.Rewrite)
    shown = preview(SERVICES_TOML.encode(), path, Cut("demo-orders"))
    assert isinstance(shown, services_rewrite.Rewrite)
    assert sorted(os.listdir(tmp_path)) == before


def test_change_keeps_every_other_byte(tmp_path):
    """Fails if a change touches any line but the changed keys' own lines."""
    path = tmp_path / "services.toml"
    data = SERVICES_TOML.encode()
    shown = preview(
        data, path, Change("sample-billing", {"localPort": 19000, "environment": "staging"})
    )
    want = SERVICES_TOML.replace("localPort = 18081\n", "localPort = 19000\n", 1)
    want = want.replace('environment = "dev"\n', 'environment = "staging"\n', 1)
    assert shown.data == want.encode()
    assert shown.text == BILLING.replace("localPort = 18081\n", "localPort = 19000\n").replace(
        'environment = "dev"\n', 'environment = "staging"\n'
    )
    before = parse_registry(data, path)
    changed = dataclasses.replace(before[1], local_port=19000, environment="staging")
    assert parse_registry(shown.data, path) == (before[0], changed, before[2])


@pytest.mark.parametrize(
    ("line", "want"),
    [
        (
            'name = "sample-billing" # "sample-billing" team',
            'name = "sample-other" # "sample-billing" team',
        ),
        ("name='sample-billing'  # team", 'name="sample-other"  # team'),
        ('name = "sample-billing"\r', 'name = "sample-other"\r'),
    ],
    ids=["comment", "single-quoted", "crlf"],
)
def test_a_rename_changes_only_the_name_value(tmp_path, line, want):
    """Fails if a rename touches any byte but the name's value."""
    path = tmp_path / "services.toml"
    text = SERVICES_TOML.replace('name = "sample-billing"', line)
    shown = preview(text.encode(), path, Change("sample-billing", {"name": "sample-other"}))
    assert shown.data == text.replace(line, want).encode()
    assert [s.name for s in parse_registry(shown.data, path)] == [
        "demo-orders",
        "sample-other",
        "demo-ledger",
    ]


@pytest.mark.parametrize("index", [0, 1, 2], ids=["first", "middle", "last"])
def test_cut_keeps_every_other_byte(tmp_path, index):
    """Fails if a cut removes anything but the entry's own lines and the blank lines after it."""
    path = tmp_path / "services.toml"
    data = SERVICES_TOML.encode()
    before = parse_registry(data, path)
    shown = preview(data, path, Cut(before[index].name))
    assert shown.data == SERVICES_TOML.replace(shown.text, "", 1).encode()
    assert shown.text.startswith("[[services]]\n")
    kept = shown.data.decode()
    for line in SERVICES_TOML.splitlines():
        if line.startswith("#") and line not in shown.text:
            assert line in kept
    assert parse_registry(shown.data, path) == before[:index] + before[index + 1 :]


def test_cutting_the_only_entry_loads_as_no_services(tmp_path):
    """Fails if cutting the one entry leaves anything but the file's leading comment."""
    path = tmp_path / "services.toml"
    shown = preview(("# portdeck services file\n" + ONE_ENTRY).encode(), path, Cut("demo-orders"))
    assert shown.data == b"# portdeck services file\n"
    assert parse_registry(shown.data, path) == ()


def test_crlf_line_endings_are_kept(tmp_path):
    """Fails if a change drops a CRLF line ending."""
    path = tmp_path / "services.toml"
    text = SERVICES_TOML.replace("\n", "\r\n")
    shown = preview(text.encode(), path, Change("sample-billing", {"localPort": 19000}))
    want = text.replace("localPort = 18081\r\n", "localPort = 19000\r\n", 1)
    assert shown.data == want.encode()


def test_proof_is_deterministic(tmp_path):
    """Fails if the proof is not a function of the file's bytes and the request alone."""
    path = tmp_path / "services.toml"
    data = SERVICES_TOML.encode()
    change = Change("sample-billing", {"localPort": 19000})
    first = preview(data, path, change).proof
    assert preview(data, path, Change("sample-billing", {"localPort": 19000})).proof == first
    other_bytes = SERVICES_TOML.replace("# billing", "# Billing").encode()
    assert preview(other_bytes, path, change).proof != first
    assert preview(data, path, Change("sample-billing", {"localPort": 19001})).proof != first
    cut = preview(data, path, Cut("sample-billing")).proof
    named = preview(data, path, Change("sample-billing", {"environment": "dev"})).proof
    assert cut != named


MULTILINE = ONE_ENTRY.replace(
    'openapiPath = "/openapi.json"\n', 'openapiPath = """\n/openapi.json"""\n'
)
INLINE = (
    'services = [{name = "demo-orders", context = "invented-ctx-east", namespace = "demo", '
    'target = "svc/demo-orders", remotePort = 8080, localPort = 18080, '
    'openapiPath = "/openapi.json", environment = "dev", readOnly = true}]\n'
)
REFUSALS = {
    "unknown-name": (SERVICES_TOML, Change("nobody", {"environment": "dev"})),
    "invalid-port": (SERVICES_TOML, Change("sample-billing", {"localPort": "abc"})),
    "port-in-use": (SERVICES_TOML, Change("sample-billing", {"localPort": 18080})),
    "unknown-key": (SERVICES_TOML, Change("sample-billing", {"colour": "blue"})),
    "rename-taken": (SERVICES_TOML, Change("sample-billing", {"name": "demo-orders"})),
    "rename-blank": (SERVICES_TOML, Change("sample-billing", {"name": " "})),
    "address-on-kubernetes": (
        SERVICES_TOML,
        Change("sample-billing", {"address": "http://127.0.0.1:19091"}),
    ),
    "context-on-address": (SERVICES_TOML, Change("demo-ledger", {"context": "invented-ctx-east"})),
    "added-key": (SERVICES_TOML, Change("sample-billing", {"openapiFile": "spec.json"})),
    "no-values": (SERVICES_TOML, Change("sample-billing", {})),
    "spread": (MULTILINE, Change("demo-orders", {"environment": "staging"})),
    "inline-table": (INLINE, Change("demo-orders", {"environment": "staging"})),
    "commented-header": (
        ONE_ENTRY.replace("[[services]]\n", "[[services]] # x\n"),
        Cut("demo-orders"),
    ),
    "invalid-toml": ("[[services]\nname = 1\n", Cut("demo-orders")),
}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_each_refusal_names_the_entry_in_one_line(tmp_path, case):
    """Fails if a request the rewrite cannot do safely is not refused in one line."""
    text, request = REFUSALS[case]
    with pytest.raises(RewriteRefused) as caught:
        preview(text.encode(), tmp_path / "services.toml", request)
    assert "\n" not in str(caught.value)


def test_the_load_check_refuses_a_mismatch(tmp_path, monkeypatch):
    """Fails if a rewrite that does not load as the requested services is not refused."""
    monkeypatch.setattr(services_rewrite, "_toml_text", lambda value: '"other"')
    with pytest.raises(RewriteRefused) as caught:
        preview(
            SERVICES_TOML.encode(),
            tmp_path / "services.toml",
            Change("sample-billing", {"environment": "staging"}),
        )
    assert "does not load as" in str(caught.value)


@pytest.mark.parametrize(
    "request_",
    [Change("sample-billing", {"localPort": 19000}), Cut("sample-billing")],
    ids=["change", "cut"],
)
def test_applied_change_and_cut_equal_the_preview(tmp_path, request_):
    """Fails if apply writes anything but the preview or leaves no owner-only copy."""
    path = _written(tmp_path)
    old = path.read_bytes()
    before = sorted(os.listdir(path.parent))
    shown = preview(old, path, request_)
    copy = apply(path, request_, shown.proof)
    assert path.read_bytes() == shown.data
    assert copy.read_bytes() == old
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    after = sorted(os.listdir(path.parent))
    assert after == sorted(before + [copy.name])
    assert [name for name in after if name.endswith(".tmp")] == []


def test_two_applies_leave_two_distinct_copies(tmp_path):
    """Fails if a second apply overwrites the first copy."""
    path = _written(tmp_path)
    first_bytes = path.read_bytes()
    change = Change("sample-billing", {"localPort": 19000})
    first = apply(path, change, preview(first_bytes, path, change).proof)
    second_bytes = path.read_bytes()
    cut = Cut("demo-orders")
    second = apply(path, cut, preview(second_bytes, path, cut).proof)
    assert first.name == "services.toml.1.bak"
    assert second.name == "services.toml.2.bak"
    assert first.read_bytes() == first_bytes
    assert second.read_bytes() == second_bytes


def test_the_file_mode_is_kept(tmp_path):
    """Fails if apply changes the services file's access mode."""
    path = _written(tmp_path)
    path.chmod(0o640)
    change = Change("sample-billing", {"localPort": 19000})
    apply(path, change, preview(path.read_bytes(), path, change).proof)
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def _fail(*args, **kwargs):
    raise OSError(errno.EIO, "simulated failure")


def _changed_after_preview(path, monkeypatch):
    request = Change("sample-billing", {"localPort": 19000})
    proof = preview(path.read_bytes(), path, request).proof
    with path.open("a") as file:
        file.write("# changed\n")
    return request, proof


def _wrong_proof(path, monkeypatch):
    proof = preview(path.read_bytes(), path, Change("sample-billing", {"localPort": 19001})).proof
    return Change("sample-billing", {"localPort": 19000}), proof


def _copy_fails(path, monkeypatch):
    request = Change("sample-billing", {"localPort": 19000})
    proof = preview(path.read_bytes(), path, request).proof
    monkeypatch.setattr(os, "fsync", _fail)
    return request, proof


def _replace_fails(path, monkeypatch):
    request = Change("sample-billing", {"localPort": 19000})
    proof = preview(path.read_bytes(), path, request).proof
    monkeypatch.setattr(os, "replace", _fail)
    return request, proof


def _core_refuses(path, monkeypatch):
    return Change("nobody", {"localPort": 19000}), (
        hashlib.sha256(path.read_bytes()).hexdigest() + ":0"
    )


APPLY_REFUSALS = {
    "changed-after-preview": _changed_after_preview,
    "wrong-proof": _wrong_proof,
    "copy-fails": _copy_fails,
    "replace-fails": _replace_fails,
    "core-refuses": _core_refuses,
}


@pytest.mark.parametrize("case", sorted(APPLY_REFUSALS))
def test_each_apply_refusal_leaves_file_and_folder_unchanged(tmp_path, monkeypatch, case):
    """Fails if a refused apply leaves any byte or file behind."""
    path = _written(tmp_path)
    request, proof = APPLY_REFUSALS[case](path, monkeypatch)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    with pytest.raises(RewriteRefused) as caught:
        apply(path, request, proof)
    assert "\n" not in str(caught.value)
    assert path.read_bytes() == old
    assert sorted(os.listdir(path.parent)) == listing


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into a read-only folder")
def test_a_read_only_folder_refuses_the_copy(tmp_path):
    """Fails if apply writes anything when it cannot save the copy."""
    path = _written(tmp_path)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    change = Change("sample-billing", {"localPort": 19000})
    proof = preview(old, path, change).proof
    path.parent.chmod(0o500)
    try:
        with pytest.raises(RewriteRefused):
            apply(path, change, proof)
    finally:
        path.parent.chmod(0o700)
    assert path.read_bytes() == old
    assert sorted(os.listdir(path.parent)) == listing


def _typed_unknown(path):
    return Change("nobody", {"environment": "dev"}), None


def _typed_invalid(path):
    return Change("sample-billing", {"localPort": "abc"}), None


def _typed_changed(path):
    request = Change("sample-billing", {"localPort": 19000})
    proof = preview(path.read_bytes(), path, request).proof
    with path.open("a") as file:
        file.write("# changed\n")
    return request, proof


def _typed_proof(path):
    proof = preview(path.read_bytes(), path, Change("sample-billing", {"localPort": 19001})).proof
    return Change("sample-billing", {"localPort": 19000}), proof


def _typed_unconfirmed(path):
    return Change("sample-billing", {"readOnly": False}), None


TYPED_REFUSALS = {
    "unknown": (_typed_unknown, True),
    "invalid": (_typed_invalid, True),
    "changed": (_typed_changed, False),
    "proof": (_typed_proof, False),
    "unconfirmed": (_typed_unconfirmed, True),
}


@pytest.mark.parametrize("reason", sorted(TYPED_REFUSALS))
def test_each_refusal_carries_its_one_reason(tmp_path, reason):
    """Fails if a refusal does not name its reason, or leaves any byte or file behind."""
    path = _written(tmp_path)
    make, at_preview = TYPED_REFUSALS[reason]
    request, proof = make(path)
    old = path.read_bytes()
    listing = sorted(os.listdir(path.parent))
    if proof is None:
        proof = hashlib.sha256(old).hexdigest() + ":0"
    calls = [lambda: apply(path, request, proof)]
    if at_preview:
        calls.append(lambda: preview(old, path, request))
    for call in calls:
        with pytest.raises(RewriteRefused) as caught:
            call()
        assert caught.value.reason == reason
        assert "\n" not in str(caught.value)
        assert path.read_bytes() == old
        assert sorted(os.listdir(path.parent)) == listing


def test_read_only_false_is_written_when_confirmed(tmp_path):
    """Fails if a confirmed readOnly false is not previewed and applied with one copy."""
    path = _written(tmp_path)
    old = path.read_bytes()
    request = Change("sample-billing", {"readOnly": False})
    shown = preview(old, path, request, confirmed=True)
    copy = apply(path, request, shown.proof, confirmed=True)
    assert path.read_bytes() == shown.data
    assert "readOnly = false" in path.read_text()
    assert [name for name in os.listdir(path.parent) if name.endswith(".bak")] == [copy.name]
    assert copy.read_bytes() == old


def test_a_denied_context_stays_changeable(tmp_path):
    """Fails if the rewrite consults the deny-list: an entry whose context it matches changes."""
    assert denied_pattern("invented-ctx-east", ("invented-ctx-*",)) is not None
    path = _written(tmp_path)
    old = path.read_bytes()
    request = Change("sample-billing", {"environment": "staging"})
    shown = preview(old, path, request)
    copy = apply(path, request, shown.proof)
    before = old.decode().split("\n")
    after = path.read_text().split("\n")
    assert len(before) == len(after)
    changed = [(b, a) for b, a in zip(before, after, strict=True) if b != a]
    assert changed == [('environment = "dev"', 'environment = "staging"')]
    assert after.index('environment = "staging"') > after.index('name = "sample-billing"')
    assert copy.exists()
    assert copy.read_bytes() == old
