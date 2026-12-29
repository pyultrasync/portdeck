"""The page's markup, styles and scripts live in page.py; proxy.py holds none of them."""

import ast
from html.parser import HTMLParser
from pathlib import Path

import pytest

from portdeck import page, proxy

LINE_ENDS = (";\n", "{\n", "}\n")
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


class _TagFinder(HTMLParser):
    """Records whether any start or end tag was reported."""

    def __init__(self):
        super().__init__()
        self.found = False

    def handle_starttag(self, tag, attrs):
        self.found = True

    def handle_endtag(self, tag):
        self.found = True


def _is_page_text(text):
    finder = _TagFinder()
    finder.feed(text)
    return finder.found or any(end in text for end in LINE_ENDS)


def _page_texts(source):
    """The (line, text) of each page text in the source, docstrings left out."""
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, DOCUMENTED) and ast.get_docstring(node, clean=False) is not None
    }
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and _is_page_text(node.value)
    ]


def _imported(source):
    """Every dotted name the source imports, `from a import b` giving both a and a.b."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            package = ["portdeck"] if node.level else []
            module = ".".join(package + ([node.module] if node.module else []))
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def test_proxy_holds_no_page_text():
    """Fails if markup, a style rule or a script line is written in proxy.py."""
    assert _page_texts(Path(proxy.__file__).read_text(encoding="utf-8")) == []


def test_page_holds_the_page_text():
    """Fails if the page text leaves page.py or the collector stops finding it."""
    assert _page_texts(Path(page.__file__).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("A = '<p id=\"x\">'", '<p id="x">'),
        ("A = f'<b>{name}'", "<b>"),
        ("A = '</section>'", "</section>"),
        (r"A = 'p { margin: 0 }\n'", "p { margin: 0 }\n"),
        (r"A = 'let a = 1;\n'", "let a = 1;\n"),
        (r"A = 'if (a) {\n'", "if (a) {\n"),
    ],
)
def test_page_text_is_flagged_once(source, text):
    """Fails if a tag, a style rule or a script line is missed or reported twice."""
    assert _page_texts(source) == [(1, text)]


@pytest.mark.parametrize(
    "source",
    [
        "A = 'refused: {name}: not sent; try again'",
        "A = 'text/html; charset=utf-8'",
        "A = \"default-src 'none'; base-uri 'self'\"",
        "A = '<' + tag + '>'",
        "def f():\n    '''Return the text inside <tag>.'''\n",
    ],
)
def test_other_text_is_not_flagged(source):
    """Fails if a refusal, a header value, a lone bracket or a docstring counts as page text."""
    assert _page_texts(source) == []


def test_page_does_not_import_proxy():
    """Fails if page.py imports portdeck.proxy, which imports page.py."""
    names = _imported(Path(page.__file__).read_text(encoding="utf-8"))
    assert "portdeck.registry" in names
    assert "portdeck.proxy" not in names
