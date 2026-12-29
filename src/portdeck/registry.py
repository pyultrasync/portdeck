"""The services file (TOML, path from settings.registry_path) loaded into one validated registry.

Invalid input raises RegistryError carrying one readable line; callers turn it into a
deliberate exit, never a traceback.
"""

import ipaddress
import string
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


class RegistryError(ValueError):
    """The services file is missing or invalid; str(error) is the one line to show."""


CALL_WAIT_DEFAULT = 30
CALL_WAIT_MAX = 86400


@dataclass(frozen=True)
class Service:
    """One registered service. An address service has address set and None for context, namespace,
    target and both ports.

    default_header names one request header and default_header_env the environment variable holding
    its full value; the value itself is never held here. trusted_certificate_file is the PEM file an
    https address service trusts besides the default authorities; the loader never opens it.
    call_wait_seconds is the wait for this service's proxied calls alone.
    """

    name: str
    context: str | None
    namespace: str | None
    target: str | None
    remote_port: int | None
    local_port: int | None
    openapi_path: str | None
    environment: str
    read_only: bool
    openapi_file: Path | None = None
    address: str | None = None
    default_header: str | None = None
    default_header_env: str | None = None
    trusted_certificate_file: Path | None = None
    call_wait_seconds: int = CALL_WAIT_DEFAULT


FIELDS = (
    ("name", "name", "text"),
    ("context", "context", "text"),
    ("namespace", "namespace", "text"),
    ("target", "target", "text"),
    ("remotePort", "remote_port", "port"),
    ("localPort", "local_port", "port"),
    ("openapiPath", "openapi_path", "text"),
    ("environment", "environment", "text"),
    ("readOnly", "read_only", "flag"),
)
OPENAPI_FILE = "openapiFile"
ADDRESS = "address"
DEFAULT_HEADER = "defaultHeader"
DEFAULT_HEADER_ENV = "defaultHeaderEnv"
TRUSTED_CERTIFICATE_FILE = "trustedCertificateFile"
CALL_WAIT = "callWaitSeconds"
HEADER_CHARS = frozenset(string.ascii_letters + string.digits + "!#$%&'*+-.^_`|~")
ENV_CHARS = frozenset(string.ascii_letters + string.digits + "_")
TOKEN_HEADER = "x-portdeck-token"
REQUEST_HEADER = "x-portdeck-request"
REQUEST_DROP = frozenset(
    {"host", "content-length", "connection", "transfer-encoding", "cookie", TOKEN_HEADER,
     REQUEST_HEADER, "origin", "referer", "proxy-authorization", "forwarded", "keep-alive",
     "proxy-connection", "te", "trailer", "upgrade"}
)
REQUEST_DROP_PREFIXES = ("sec-", "x-forwarded-")
ADDRESS_SCHEMES = {"http": 80, "https": 443}
KUBERNETES_KEYS = ("context", "namespace", "target", "remotePort", "localPort")
LABEL_MAX = 63
LABEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def dns_label(text: str) -> bool:
    """True when text is a Kubernetes DNS-1123 label: 1 to 63 lowercase letters, digits or '-',
    starting and ending with a letter or digit."""
    return (
        type(text) is str
        and 0 < len(text) <= LABEL_MAX
        and set(text) <= LABEL_CHARS
        and text[0] != "-"
        and text[-1] != "-"
    )


def _address(label: str, value: object) -> str:
    """The base address unchanged, or RegistryError naming the service in one line."""
    if not (type(value) is str and value.strip() != ""):
        raise RegistryError(f"service {label}: address must be a non-empty string")
    if any(c < " " or c == "\x7f" for c in value):
        raise RegistryError(f"service {label}: address must not contain control characters")
    try:
        parts = urlsplit(value)
        if parts.port == 0:
            raise ValueError
    except ValueError:
        raise RegistryError(
            f"service {label}: address is not a valid http or https address"
        ) from None
    if parts.scheme not in ADDRESS_SCHEMES:
        raise RegistryError(f"service {label}: address must start with http:// or https://")
    if "@" in parts.netloc:
        raise RegistryError(f"service {label}: address must not carry a user name or password")
    if not parts.hostname:
        raise RegistryError(f"service {label}: address must name a host")
    if "?" in value or "#" in value:
        raise RegistryError(f"service {label}: address must not carry a query or fragment")
    return value


def _loopback_port(address: str) -> int | None:
    """The port a loopback address uses (its scheme's default when none is given); None when the
    host is not localhost, 127.0.0.0/8 or ::1. Resolves no name."""
    parts = urlsplit(address)
    host = parts.hostname
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        return None
    return parts.port if parts.port is not None else ADDRESS_SCHEMES[parts.scheme]


def _certificate_path(label: str, value: object, address: str | None, base: Path) -> Path:
    """The certificate file's path, resolved as openapiFile is, or RegistryError in one line; the
    file itself is opened only when a connection needs it."""
    field = f"service {label}: {TRUSTED_CERTIFICATE_FILE}"
    if not (type(value) is str and value.strip() != ""):
        raise RegistryError(f"{field} must be a non-empty string")
    if any(c < " " or c == "\x7f" for c in value):
        raise RegistryError(f"{field} must not contain control characters")
    if address is None or urlsplit(address).scheme != "https":
        raise RegistryError(f"{field} needs an address that starts with https://")
    try:
        return base / Path(value).expanduser()
    except RuntimeError:
        raise RegistryError(f"{field} names an unknown home folder: {value}") from None


def _service(index: int, table: Mapping[str, object], base: Path) -> Service:
    name = table.get("name")
    label = name if type(name) is str and name else f"services[{index}]"
    known = {key for key, _, _ in FIELDS} | {
        OPENAPI_FILE, ADDRESS, DEFAULT_HEADER, DEFAULT_HEADER_ENV, TRUSTED_CERTIFICATE_FILE,
        CALL_WAIT,
    }
    for key in sorted(table):
        if key not in known:
            raise RegistryError(f"service {label}: unknown field {key!r}")
    if "openapiPath" in table and OPENAPI_FILE in table:
        raise RegistryError(f"service {label}: set openapiPath or openapiFile, not both")
    addressed = ADDRESS in table
    if addressed:
        for key in KUBERNETES_KEYS:
            if key in table:
                raise RegistryError(f"service {label}: address cannot be set together with {key}")
    values = {}
    for key, attr, kind in FIELDS:
        if addressed and key in KUBERNETES_KEYS:
            values[attr] = None
            continue
        if key == "openapiPath" and "openapiPath" not in table:
            values[attr] = None
            continue
        if key not in table:
            raise RegistryError(f"service {label}: missing required field {key!r}")
        value = table[key]
        if kind == "text" and not (type(value) is str and value.strip() != ""):
            raise RegistryError(f"service {label}: {key} must be a non-empty string")
        if kind == "port" and not (type(value) is int and 1 <= value <= 65535):
            raise RegistryError(
                f"service {label}: {key} must be a whole number between 1 and 65535, "
                f"got {value!r}"
            )
        if kind == "flag" and type(value) is not bool:
            raise RegistryError(f"service {label}: readOnly must be true or false, got {value!r}")
        values[attr] = value
    if addressed:
        values["address"] = _address(label, table[ADDRESS])
    if OPENAPI_FILE in table:
        local = table[OPENAPI_FILE]
        if not (type(local) is str and local.strip() != ""):
            raise RegistryError(f"service {label}: openapiFile must be a non-empty string")
        values["openapi_file"] = base / Path(local).expanduser()
    if DEFAULT_HEADER in table or DEFAULT_HEADER_ENV in table:
        for key in (DEFAULT_HEADER, DEFAULT_HEADER_ENV):
            if key not in table:
                raise RegistryError(
                    f"service {label}: defaultHeader and defaultHeaderEnv must be set together; "
                    f"{key} is missing"
                )
        header = table[DEFAULT_HEADER]
        if not (type(header) is str and header and set(header) <= HEADER_CHARS):
            raise RegistryError(f"service {label}: defaultHeader must be a valid HTTP header name")
        lowered = header.lower()
        if lowered in REQUEST_DROP or lowered.startswith(REQUEST_DROP_PREFIXES):
            raise RegistryError(
                f"service {label}: defaultHeader names a header portdeck never sends"
            )
        variable = table[DEFAULT_HEADER_ENV]
        if not (
            type(variable) is str
            and variable
            and set(variable) <= ENV_CHARS
            and variable[0] not in string.digits
        ):
            raise RegistryError(
                f"service {label}: defaultHeaderEnv must be an environment variable name: "
                "letters, digits and _ only, not starting with a digit"
            )
        values["default_header"] = header
        values["default_header_env"] = variable
    if TRUSTED_CERTIFICATE_FILE in table:
        values["trusted_certificate_file"] = _certificate_path(
            label, table[TRUSTED_CERTIFICATE_FILE], values.get("address"), base
        )
    if CALL_WAIT in table:
        wait = table[CALL_WAIT]
        if not (type(wait) is int and 1 <= wait <= CALL_WAIT_MAX):
            raise RegistryError(
                f"service {label}: {CALL_WAIT} must be a whole number of seconds between 1 and "
                f"{CALL_WAIT_MAX}, got {wait!r}"
            )
        values["call_wait_seconds"] = wait
    return Service(**values)


def parse_registry(data: bytes, path: Path) -> tuple[Service, ...]:
    """Validate the services file bytes read from `path`; services are returned in file order."""
    try:
        document = tomllib.loads(data.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        detail = str(error).replace("\n", " ")
        raise RegistryError(f"{path}: not valid TOML: {detail}") from None
    services = document.get("services", [])
    if not isinstance(services, list) or any(not isinstance(t, dict) for t in services):
        raise RegistryError(f"{path}: expected [[services]] tables")
    registry = tuple(_service(index, table, path.parent) for index, table in enumerate(services))
    seen_names: dict[str, bool] = {}
    seen_ports: dict[int, str] = {}
    for service in registry:
        name, port = service.name, service.local_port
        if name in seen_names:
            raise RegistryError(f"service {name}: name is used more than once")
        seen_names[name] = True
        if port is None:
            continue
        if port in seen_ports:
            raise RegistryError(
                f"service {name}: localPort {port} is already used by {seen_ports[port]}"
            )
        seen_ports[port] = name
    for service in registry:
        if service.address is None:
            continue
        port = _loopback_port(service.address)
        if port in seen_ports:
            raise RegistryError(
                f"service {service.name}: address port {port} is already used by "
                f"{seen_ports[port]} as its localPort"
            )
    return registry


def load_registry(path: Path) -> tuple[Service, ...]:
    """Read and validate the services file at `path`; services are returned in file order."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise RegistryError(f"services file not found: {path}") from None
    except OSError as error:
        raise RegistryError(f"cannot read services file {path}: {error.strerror}") from None
    return parse_registry(data, path)
