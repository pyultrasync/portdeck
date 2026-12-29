"""No test reads a #portdeck-catalog cell by position; tests use cellText/partText/catalogCell or
td[data-col=...].

This is a plain text scan of tests/**/*.py and tests/**/*.js. It cannot follow aliasing: for
example, a row stored in a variable and indexed later, or a Python index on an emitted
rowTexts() result.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
SELF = Path(__file__).resolve()
CATALOG = "portdeck-catalog"
CONTEXT_LINES = 3
SUFFIXES = (".py", ".js")
# rowTexts() reads only #portdeck-catalog (tests/page_dom.js), so these are always flagged.
ROW_READS = (
    re.compile(r"rowTexts\(\)\[[^\]]*\]\s*\[\s*\d+\s*\]"),
    re.compile(r"rowTexts\(\)\[[^\]]*\]\s*(?:\.slice\(|\[\s*-?\d*\s*:)"),
)
# These are flagged only when CATALOG appears on the match line or in one of the
# CONTEXT_LINES lines before it.
CELL_READS = (
    re.compile(r"\.cells\[\s*\d+\s*\]"),
    re.compile(r"td:nth-child\(\s*\d+\s*\)"),
    re.compile(r"querySelectorAll\(\s*\\?[\"']td\\?[\"']\s*\)\[\s*\d+\s*\]"),
)


def violations(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    found: list[tuple[int, str]] = []
    for no, line in enumerate(lines, start=1):
        window = "\n".join(lines[max(0, no - 1 - CONTEXT_LINES):no])
        for pattern in ROW_READS:
            for m in pattern.finditer(line):
                found.append((no, m.group(0)))
        if CATALOG in window:
            for pattern in CELL_READS:
                for m in pattern.finditer(line):
                    found.append((no, m.group(0)))
    return found


def scan(root: Path, skip: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*")):
        if not (path.is_file() and path.suffix in SUFFIXES and path.resolve() != skip):
            continue
        for no, text in violations(path.read_text(encoding="utf-8")):
            found.append(f"{path.relative_to(root).as_posix()}:{no}: {text}")
    return found


@pytest.mark.parametrize(
    "fixture, flagged",
    [
        ('$$("#portdeck-catalog tbody tr")[0].cells[1].textContent', ".cells[1]"),
        ("rowTexts()[0][2]", "rowTexts()[0][2]"),
        ("rowTexts()[i].slice(1, 3)", "rowTexts()[i].slice("),
        ("rowTexts()[0][1:3]", "rowTexts()[0][1:"),
        ('$("#portdeck-catalog tbody tr td:nth-child(2)")', "td:nth-child(2)"),
        (
            "$$('#portdeck-catalog tbody tr')[0].querySelectorAll('td')[3]",
            "querySelectorAll('td')[3]",
        ),
    ],
    ids=["cells", "row-index", "row-slice", "row-range", "nth-child", "td-index"],
)
def test_matcher_flags_each_positional_family(fixture: str, flagged: str) -> None:
    """Fails if the matcher misses one family of positional catalog cell reads."""
    assert violations(fixture) == [(1, flagged)]


@pytest.mark.parametrize(
    "fixture",
    [
        'cellText(0, "service")',
        'partText(1, "forward", "state")',
        'catalogCell($$("#portdeck-catalog tbody tr")[1], "service")',
        '$$("#portdeck-catalog td[data-col=\\"service\\"]")',
    ],
)
def test_named_reads_are_not_flagged(fixture: str) -> None:
    """Fails if the matcher flags a read of a catalog cell by name."""
    assert violations(fixture) == []


def test_other_tables_are_not_flagged() -> None:
    """Fails if a positional read of a table other than the catalog is flagged."""
    assert violations('$$("#portdeck-listing-rows tr").map((r) => r.cells[0].textContent)') == []


def test_a_catalog_reference_within_context_lines_scopes_a_cell_read() -> None:
    """Fails if the catalog window does not reach exactly CONTEXT_LINES lines back."""
    text = "$$('#portdeck-catalog tbody tr').map((r) =>\n  r.cells[0])"
    assert violations(text) == [(2, ".cells[0]")]
    # CONTEXT_LINES + 1 line breaks put the catalog line 4 lines before the read, outside
    # the window of the read line plus the 3 lines before it.
    far = "$$('#portdeck-catalog tbody tr').map((r) =>" + "\n" + "\n" * CONTEXT_LINES
    far += "  r.cells[0])"
    assert violations(far) == []


def test_report_names_file_line_and_text(tmp_path: Path) -> None:
    """Fails if a scan report omits the relative path, line number or matched text."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "test_x.py").write_text(
        'ok = 1\nrows = "rowTexts()[0][1]"\n', encoding="utf-8"
    )
    (tmp_path / "skip.py").write_text("rowTexts()[0][1]", encoding="utf-8")
    found = scan(tmp_path, (tmp_path / "skip.py").resolve())
    assert found == ["sub/test_x.py:2: rowTexts()[0][1]"]


def test_scan_covers_page_scripts_and_skips_itself() -> None:
    """Fails if the scan misses the page scripts or flags this file's own fixtures."""
    scanned = {p.resolve() for p in TESTS.rglob("*") if p.is_file() and p.suffix in SUFFIXES}
    assert (TESTS / "page_dom.js").resolve() in scanned
    assert (TESTS / "page_harness.py").resolve() in scanned
    assert SELF in scanned
    # Vacuous today; locks the self-skip.
    assert all(not entry.startswith(SELF.name + ":") for entry in scan(TESTS, SELF))
    # This file's own fixtures would be flagged without the skip.
    assert scan(TESTS, Path("/nonexistent")) != []


def test_no_positional_catalog_cell_reads_in_tests() -> None:
    """Fails if any test reads a #portdeck-catalog cell by position."""
    found = scan(TESTS, SELF)
    assert found == [], "positional #portdeck-catalog cell reads; read cells by name:\n" + "\n".join(
        found
    )
