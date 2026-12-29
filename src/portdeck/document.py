"""Reads one API document's bytes, JSON first and then YAML, as plain JSON-compatible data."""

import json
import math

import yaml

YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
YAML_TAG = "tag:yaml.org,2002:"
YAML_TEXT = frozenset(
    YAML_TAG + kind for kind in ("str", "timestamp", "binary", "value", "merge")
)
NOT_JSON = "is not a JSON document"
NOT_READABLE = "is not a JSON or YAML document"
NOT_PLAIN = "holds a YAML tag or key that JSON cannot carry"
REFERS_TO_ITSELF = "holds a YAML alias that refers to itself"
TOO_LARGE_EXPANDED = "is larger than {limit} bytes once its YAML aliases are expanded"


class DocumentError(ValueError):
    """Why a document cannot be read: one line that follows the document's name."""


class DocumentTooLarge(DocumentError):
    """A YAML document whose expanded content passes the size limit."""


def read_document(content: bytes, limit: int) -> object:
    """The document's data: exactly json.loads when content is JSON, else its YAML content.

    YAML is composed into nodes and never constructed, so no tag creates an object. Raises
    DocumentError with one fixed line; the parser's own message is never repeated."""
    try:
        return json.loads(content)
    except (ValueError, RecursionError):
        pass
    try:
        root = yaml.compose(content, Loader=YAML_LOADER)
        if not isinstance(root, yaml.MappingNode):
            raise DocumentError(NOT_JSON)
        return _YamlData(limit).read(root)
    except DocumentError:
        raise
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):
        evident = content.lstrip()[:1] in (b"{", b"[")
        raise DocumentError(NOT_JSON if evident else NOT_READABLE) from None


class _YamlData:
    """Turns composed YAML nodes into JSON-compatible data, counting every visit, so an alias
    is charged each time it is expanded."""

    def __init__(self, limit: int):
        self.limit = limit
        self.left = limit
        self.open: set[int] = set()

    def read(self, node: yaml.Node) -> object:
        if isinstance(node, yaml.ScalarNode):
            self._charge(len(node.value) + 1)
            return _scalar(node)
        self._charge(3)
        if id(node) in self.open:
            raise DocumentError(REFERS_TO_ITSELF)
        self.open.add(id(node))
        data = self._mapping(node) if isinstance(node, yaml.MappingNode) else self._sequence(node)
        self.open.remove(id(node))
        return data

    def _charge(self, size: int) -> None:
        self.left -= size
        if self.left < 0:
            raise DocumentTooLarge(TOO_LARGE_EXPANDED.format(limit=self.limit))

    def _sequence(self, node: yaml.SequenceNode) -> list:
        if node.tag != YAML_TAG + "seq":
            raise DocumentError(NOT_PLAIN)
        return [self.read(item) for item in node.value]

    def _mapping(self, node: yaml.MappingNode) -> dict:
        """A key is always its text as written; a key set here wins over a merged (<<) one."""
        if node.tag != YAML_TAG + "map":
            raise DocumentError(NOT_PLAIN)
        merged: dict = {}
        own: dict = {}
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode):
                raise DocumentError(NOT_PLAIN)
            _scalar(key)
            if key.tag == YAML_TAG + "merge":
                sources = value.value if isinstance(value, yaml.SequenceNode) else [value]
                for source in sources:
                    if not isinstance(source, yaml.MappingNode):
                        raise DocumentError(NOT_PLAIN)
                    merged = {**self.read(source), **merged}
                continue
            self._charge(len(key.value) + 3)
            own[key.value] = self.read(value)
        return {**merged, **own}


def _scalar(node: yaml.ScalarNode) -> object:
    """null, true and false, whole numbers and finite numbers as JSON has them; every other
    standard scalar (a date, yes, no, on, off, .inf, .nan, 12:30) is its text as written."""
    text = node.value
    if node.tag in YAML_TEXT:
        return text
    if node.tag == YAML_TAG + "null":
        return None
    if node.tag == YAML_TAG + "bool":
        return {"true": True, "false": False}.get(text.lower(), text)
    if node.tag == YAML_TAG + "int":
        for base in (10, 0):
            try:
                return int(str(int(text, base)))
            except ValueError:
                continue
        return text
    if node.tag == YAML_TAG + "float":
        try:
            number = float(text)
        except ValueError:
            return text
        return number if math.isfinite(number) else text
    raise DocumentError(NOT_PLAIN)
