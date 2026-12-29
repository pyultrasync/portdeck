"""The append-only services-file writer, held on invented services in tmp_path only."""

import pytest

from portdeck import cli
from portdeck.registry import FIELDS, load_registry
from portdeck.writer import (
    REFUSED_CHANGED,
    REFUSED_INVALID,
    REFUSED_PROOF,
    AddRefused,
    Preview,
    add,
    preview,
)

SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)
ENTRY = {
    "name": "invented-new",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-new",
    "remotePort": 8080,
    "localPort": 18090,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
ENTRY_TEXT = (
    "\n[[services]]\n"
    'name = "invented-new"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/invented-new"\n'
    "remotePort = 8080\n"
    "localPort = 18090\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


@pytest.fixture
def path(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    return services


def _refused(reason: str, call, *args) -> AddRefused:
    with pytest.raises(AddRefused) as caught:
        call(*args)
    assert caught.value.reason == reason
    assert "\n" not in str(caught.value)
    return caught.value


def test_preview_is_stable_and_writes_nothing(path):
    """Fails if two previews of one entry differ or a preview changes the file."""
    before = path.read_bytes()
    assert preview(path, ENTRY) == preview(path, ENTRY)
    assert path.read_bytes() == before


def test_preview_renders_the_exact_entry_in_fields_order(path):
    """Fails if the rendered entry differs from the FIELDS-ordered text with readOnly = true."""
    text = preview(path, ENTRY).text
    assert text == ENTRY_TEXT
    assert [line.split(" = ", 1)[0] for line in text.splitlines()[2:]] == [k for k, _, _ in FIELDS]
    assert text.count("readOnly = true") == 1


@pytest.mark.parametrize("kind", ["none", "empty", "garbage", "other-entry"])
def test_add_with_a_wrong_proof_is_refused(path, kind):
    """Fails if add appends without the proof of this very entry."""
    other = preview(path, ENTRY | {"name": "invented-other"}).proof
    proof = {"none": None, "empty": "", "garbage": "not-a-proof", "other-entry": other}[kind]
    before = path.read_bytes()
    _refused(REFUSED_PROOF, add, path, ENTRY, proof)
    assert path.read_bytes() == before


@pytest.mark.parametrize("edit", ["append", "byte"])
def test_add_after_the_file_changed_is_refused(path, edit):
    """Fails if add appends to a file that changed since its preview."""
    proof = preview(path, ENTRY).proof
    if edit == "append":
        with path.open("a") as file:
            file.write("# edit\n")
    else:
        path.write_text(SERVICES_TOML.replace('"dev"', '"dew"', 1))
    edited = path.read_bytes()
    _refused(REFUSED_CHANGED, add, path, ENTRY, proof)
    assert path.read_bytes() == edited


def _without(key: str) -> dict:
    entry = dict(ENTRY)
    entry.pop(key)
    return entry


INVALID = {
    "duplicate-name": ENTRY | {"name": "demo-orders"},
    "duplicate-port": ENTRY | {"localPort": 18080},
    "text-port": ENTRY | {"remotePort": "8080"},
    "unknown-field": ENTRY | {"readonly": True},
    "missing-namespace": _without("namespace"),
    "read-only-text": ENTRY | {"readOnly": "false"},
    "read-only-false": ENTRY | {"readOnly": False},
    "both-documents": ENTRY | {"openapiFile": "docs/demo.json"},
    "lone-surrogate": ENTRY | {"environment": "\ud800"},
}


@pytest.mark.parametrize("case", sorted(INVALID))
def test_an_invalid_entry_is_refused_at_preview_and_add(path, case):
    """Fails if an entry the loader would refuse can be previewed or appended."""
    entry = INVALID[case]
    before = path.read_bytes()
    _refused(REFUSED_INVALID, preview, path, entry)
    good = preview(path, ENTRY).proof
    for proof in [None, good]:
        _refused(REFUSED_INVALID, add, path, entry, proof)
    assert path.read_bytes() == before


def test_a_valid_add_appends_the_previewed_text(path):
    """Fails if add writes other than the previewed text, or the prior services change."""
    before = path.read_bytes()
    prior = load_registry(path)
    shown = preview(path, ENTRY)
    assert add(path, ENTRY, shown.proof) == shown
    assert path.read_bytes() == before + shown.text.encode()
    loaded = load_registry(path)
    assert loaded[:-1] == prior
    new = loaded[-1]
    assert new.name == "invented-new" and new.read_only is True


def test_a_replayed_add_is_refused(path):
    """Fails if the same add can append twice."""
    shown = preview(path, ENTRY)
    add(path, ENTRY, shown.proof)
    after = path.read_bytes()
    with pytest.raises(AddRefused):
        add(path, ENTRY, shown.proof)
    assert path.read_bytes() == after


@pytest.mark.parametrize("content", [SERVICES_TOML.rstrip("\n"), cli.EMPTY_SERVICES])
def test_an_add_loads_after_any_file_ending(path, content):
    """Fails if a file without a final newline, or the first-run seed, cannot take an add."""
    path.write_text(content)
    count = len(load_registry(path))
    add(path, ENTRY, preview(path, ENTRY).proof)
    loaded = load_registry(path)
    assert len(loaded) == count + 1 and loaded[-1].name == "invented-new"


def test_awkward_text_round_trips(path):
    """Fails if a quote, backslash, control character or non-ASCII text loads back changed."""
    odd = 'a"b\\c\nd\te\x7ff é 😀'
    entry = ENTRY | {"name": "n-" + odd, "environment": "e-" + odd, "target": "t-" + odd}
    add(path, entry, preview(path, entry).proof)
    new = load_registry(path)[-1]
    assert (new.name, new.environment, new.target) == ("n-" + odd, "e-" + odd, "t-" + odd)


def test_a_missing_or_broken_file_is_refused(tmp_path):
    """Fails if a missing or unparseable services file is previewed, appended to or created."""
    missing = tmp_path / "absent.toml"
    _refused(REFUSED_INVALID, preview, missing, ENTRY)
    _refused(REFUSED_INVALID, add, missing, ENTRY, "x:y")
    assert not missing.exists()
    broken = tmp_path / "broken.toml"
    broken.write_text("services = [")
    _refused(REFUSED_INVALID, preview, broken, ENTRY)
    _refused(REFUSED_INVALID, add, broken, ENTRY, "x:y")
    assert broken.read_text() == "services = ["


def test_a_local_document_entry_renders_in_the_openapi_path_slot(path):
    """Fails if openapiFile is not rendered where openapiPath goes or loads elsewhere."""
    entry = _without("openapiPath") | {"openapiFile": "docs/demo.json"}
    shown = preview(path, entry)
    assert isinstance(shown, Preview)
    assert 'localPort = 18090\nopenapiFile = "docs/demo.json"\nenvironment = "dev"\n' in shown.text
    add(path, entry, shown.proof)
    new = load_registry(path)[-1]
    assert new.openapi_file == path.parent / "docs/demo.json"
    assert new.openapi_path is None
