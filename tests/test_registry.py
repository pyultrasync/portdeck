import json
from pathlib import Path

import pytest

from portdeck.registry import RegistryError, Service, load_registry

KEYS = [
    "name",
    "context",
    "namespace",
    "target",
    "remotePort",
    "localPort",
    "openapiPath",
    "environment",
    "readOnly",
]


def _table(**overrides: object) -> dict[str, object]:
    table: dict[str, object] = {
        "name": "demo-orders",
        "context": "demo-cluster",
        "namespace": "demo",
        "target": "svc/demo-orders",
        "remotePort": 8080,
        "localPort": 18080,
        "openapiPath": "/openapi.json",
        "environment": "dev",
        "readOnly": False,
    }
    table.update(overrides)
    return table


def _value(value: object) -> str:
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    if type(value) is float:
        return repr(value)
    return json.dumps(value)


def _write(tmp_path: Path, *tables: dict[str, object]) -> Path:
    blocks = [
        "[[services]]\n" + "".join(f"{key} = {_value(value)}\n" for key, value in table.items())
        for table in tables
    ]
    path = tmp_path / "services.toml"
    path.write_text("\n".join(blocks))
    return path


def _error(path: Path, match: str) -> str:
    with pytest.raises(RegistryError, match=match) as caught:
        load_registry(path)
    message = str(caught.value)
    assert "\n" not in message
    return message


def test_a_valid_file_loads_every_service_in_file_order(tmp_path):
    """Fails if a valid file does not load into the expected Service records in file order."""
    billing = _table(
        name="sample-billing",
        target="svc/sample-billing",
        remotePort=8000,
        localPort=18081,
        environment="staging",
        readOnly=True,
    )
    path = _write(tmp_path, _table(), billing)
    assert load_registry(path) == (
        Service(
            name="demo-orders",
            context="demo-cluster",
            namespace="demo",
            target="svc/demo-orders",
            remote_port=8080,
            local_port=18080,
            openapi_path="/openapi.json",
            environment="dev",
            read_only=False,
        ),
        Service(
            name="sample-billing",
            context="demo-cluster",
            namespace="demo",
            target="svc/sample-billing",
            remote_port=8000,
            local_port=18081,
            openapi_path="/openapi.json",
            environment="staging",
            read_only=True,
        ),
    )


def test_an_empty_services_list_is_an_empty_registry(tmp_path):
    """Fails if `services = []` is refused instead of loading as no services."""
    path = tmp_path / "services.toml"
    path.write_text("services = []\n")
    assert load_registry(path) == ()


def test_an_absent_file_raises_one_readable_line(tmp_path):
    """Fails if a missing services file is not reported as one line naming its path."""
    path = tmp_path / "absent.toml"
    assert str(path) in _error(path, "^services file not found: ")


def test_unparseable_toml_raises_one_readable_line(tmp_path):
    """Fails if a file that is not TOML is not reported as one 'not valid TOML' line."""
    path = tmp_path / "services.toml"
    path.write_text("services = [")
    _error(path, "not valid TOML")


@pytest.mark.parametrize("content", ["", "# only a comment\n", 'title = "demo"\n'])
def test_a_file_without_services_tables_is_an_empty_registry(tmp_path, content):
    """Fails if a file with no [[services]] tables is refused instead of loading as no services."""
    path = tmp_path / "services.toml"
    path.write_text(content)
    assert load_registry(path) == ()


@pytest.mark.parametrize(
    "content",
    ['services = "demo"\n', "services = 1\n", "services = [1]\n", '[services]\nname = "demo-orders"\n'],
)
def test_a_services_key_of_the_wrong_type_is_refused(tmp_path, content):
    """Fails if a services key that is not a list of tables is accepted."""
    path = tmp_path / "services.toml"
    path.write_text(content)
    _error(path, r"expected \[\[services\]\] tables")


@pytest.mark.parametrize("key", [k for k in KEYS if k != "openapiPath"])
def test_a_missing_field_is_refused(tmp_path, key):
    """Fails if a service missing any of the eight required keys is accepted."""
    table = _table()
    table.pop(key)
    _error(_write(tmp_path, table), f"missing required field '{key}'")


@pytest.mark.parametrize("key", ["remotePort", "localPort"])
@pytest.mark.parametrize("value", ["8080", 8080.5, True, 0, 65536])
def test_a_port_that_is_not_a_whole_number_in_range_is_refused(tmp_path, key, value):
    """Fails if a port that is text, fractional, boolean or out of range is accepted."""
    path = _write(tmp_path, _table(**{key: value}))
    _error(path, "must be a whole number between 1 and 65535")


@pytest.mark.parametrize("value", ["yes", 1])
def test_a_read_only_flag_that_is_not_a_boolean_is_refused(tmp_path, value):
    """Fails if readOnly accepts anything but true or false."""
    _error(_write(tmp_path, _table(readOnly=value)), "readOnly must be true or false")


@pytest.mark.parametrize("key", ["name", "context"])
def test_an_empty_text_field_is_refused(tmp_path, key):
    """Fails if an empty name or context is accepted."""
    _error(_write(tmp_path, _table(**{key: ""})), "must be a non-empty string")


def test_a_duplicate_name_is_refused(tmp_path):
    """Fails if two services may share a name."""
    path = _write(tmp_path, _table(), _table(localPort=18081))
    _error(path, "service demo-orders: name is used more than once")


def test_a_duplicate_local_port_is_refused(tmp_path):
    """Fails if two services may share a localPort, or the error does not name the owner."""
    path = _write(tmp_path, _table(), _table(name="sample-billing"))
    _error(path, "localPort 18080 is already used by demo-orders")


def test_an_unknown_field_is_refused(tmp_path):
    """Fails if a misspelt key such as 'readonly' is silently ignored."""
    _error(_write(tmp_path, _table(readonly=True)), "unknown field 'readonly'")


def test_a_relative_openapi_file_resolves_against_the_services_file_folder(tmp_path, monkeypatch):
    """Fails if a relative openapiFile resolves against the working directory."""
    conf = tmp_path / "conf"
    conf.mkdir()
    table = _table(openapiFile="specs/demo-orders.json")
    table.pop("openapiPath")
    path = _write(conf, table)
    monkeypatch.chdir(tmp_path)
    (service,) = load_registry(path)
    assert service.openapi_file == tmp_path / "conf" / "specs" / "demo-orders.json"
    assert service.openapi_path is None


def test_an_absolute_openapi_file_is_kept(tmp_path):
    """Fails if an absolute openapiFile is changed at load."""
    table = _table(openapiFile=str(tmp_path / "x.json"))
    table.pop("openapiPath")
    (service,) = load_registry(_write(tmp_path, table))
    assert service.openapi_file == tmp_path / "x.json"


def test_a_home_relative_openapi_file_expands(tmp_path, monkeypatch):
    """Fails if a leading ~ in openapiFile is not the home folder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    table = _table(openapiFile="~/specs/x.json")
    table.pop("openapiPath")
    (service,) = load_registry(_write(tmp_path, table))
    assert service.openapi_file == tmp_path / "specs" / "x.json"


def test_openapi_path_and_openapi_file_together_are_refused(tmp_path):
    """Fails if a service may set both openapiPath and openapiFile."""
    path = _write(tmp_path, _table(openapiFile="x.json"))
    _error(path, "service demo-orders: set openapiPath or openapiFile, not both")


def test_an_empty_openapi_file_is_refused(tmp_path):
    """Fails if an empty openapiFile is accepted."""
    table = _table(openapiFile="")
    table.pop("openapiPath")
    _error(_write(tmp_path, table), "openapiFile must be a non-empty string")


def test_a_file_without_openapi_file_loads_as_before(tmp_path):
    """Fails if a service without openapiFile loads differently than before."""
    (service,) = load_registry(_write(tmp_path, _table()))
    assert service.openapi_file is None
    assert service.openapi_path == "/openapi.json"


def test_a_missing_local_document_is_not_checked_at_load(tmp_path):
    """Fails if load refuses an openapiFile that names an absent file."""
    table = _table(openapiFile="absent/demo-orders.json")
    table.pop("openapiPath")
    (service,) = load_registry(_write(tmp_path, table))
    assert not service.openapi_file.exists()


@pytest.mark.parametrize("addressed", [False, True], ids=["kubernetes", "address"])
def test_a_stated_call_wait_loads_and_none_is_thirty_seconds(tmp_path, addressed):
    """Fails if a stated callWaitSeconds is not loaded or an unstated one is not 30."""
    table = _table()
    if addressed:
        for key in ("context", "namespace", "target", "remotePort", "localPort"):
            table.pop(key)
        table["address"] = "http://ledger.example:8080"
    (service,) = load_registry(_write(tmp_path, table))
    assert service.call_wait_seconds == 30
    for wait in (1, 120, 86400):
        (service,) = load_registry(_write(tmp_path, {**table, "callWaitSeconds": wait}))
        assert service.call_wait_seconds == wait


@pytest.mark.parametrize(
    "value",
    [0, -5, 86401, True, False, "45", 45.5, float("nan"), float("inf"), float("-inf")],
)
def test_a_call_wait_that_is_not_whole_seconds_in_range_is_refused(tmp_path, value):
    """Fails if callWaitSeconds accepts anything but a whole number from 1 to 86400."""
    path = _write(tmp_path, _table(callWaitSeconds=value))
    _error(path, "^service demo-orders: callWaitSeconds must be a whole number of seconds")
