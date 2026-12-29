"""SETUP.md's Dashboard section, the links of README.md and SETUP.md, and README.md's images."""

import hashlib
import re
import zlib
from pathlib import Path

import pytest
from test_declarations import (
    BADGE_DARK_ADDRESS,
    BADGE_LIGHT_ADDRESS,
    BRANCH,
    DECLARED_HOME,
    HOME_PAGE,
    MARK,
    MARK_ADDRESS,
    PICTURE,
    PICTURE_ADDRESS,
)
from test_readme_demo_picture import script
from test_setup_doc import BADGE_HOST, README, SETUP_ADDRESS

from portdeck import page, proxy

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / "docs" / "SETUP.md").read_text()
PAGE_SOURCE = Path(page.__file__).read_text()
WALKTHROUGH = "Managing services from the dashboard"
LINK = re.compile(r"\]\(([^)#\s]*)#?([^)\s]*)\)")
# A PNG file's signature and the head of its first chunk; its width and height come next.
PNG_START = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
# The approved mark, byte for byte.
MARK_SHA256 = "48f644ca979bf16085463f1b438df321afc002cdac6eb94f84c553a6b9f63213"
# The family badge's block in the README: the dark image for a dark colour scheme only, and the
# light one everywhere else, PyPI's page included.
BADGE = f"""<picture>
  <source media="(prefers-color-scheme: dark)" srcset="{BADGE_DARK_ADDRESS}">
  <img src="{BADGE_LIGHT_ADDRESS}" alt="from the pyultrasync family" width="234">
</picture>"""
MARK_IMAGE = f'<img src="{MARK_ADDRESS}" alt="portdeck" width="96">'
LICENCE_BADGE = (
    f'<a href="{DECLARED_HOME}/blob/{BRANCH}/LICENSE">'
    f'<img src="https://{BADGE_HOST}/badge/licence-Apache--2.0-blue" alt="Licence: Apache-2.0"></a>'
)
# The README's header, line by line: the mark, the title, the promise, the licence and Python
# badges, then the family badge.
HEADER = re.compile(
    rf"""<div align="center">
{re.escape(MARK_IMAGE)}
<h1>portdeck</h1>
<p><strong>[^<\n]+</strong></p>
<p>
{re.escape(LICENCE_BADGE)}
<img src="https://{re.escape(BADGE_HOST)}/badge/python-[^"\s]+" alt="[^"\n]+">
</p>
{re.escape(BADGE)}
</div>"""
)
# The approved badge images, byte for byte.
BADGE_LIGHT_SHA256 = "a5d522365bc340266c4f613e57214c0cc2eb39ee01d6993cab34ae7a302a8a8b"
BADGE_DARK_SHA256 = "74a5e35339448e67657e75dac0b2e6b48fcfa129df7be8122732c0f482c8b1aa"
BUTTON_TEXT = ("list", "preview", "add", "save", "API viewer", "add a service at an address")


def _dashboard() -> str:
    """The body of SETUP.md's Dashboard section, up to the next level-2 heading."""
    return SETUP.split("\n## Dashboard\n", 1)[1].split("\n## ", 1)[0]


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^a-z0-9 _-]", "", heading.lower()).replace(" ", "-")


def _anchors(document: Path) -> set[str]:
    """The anchor of every heading in one document."""
    return {_slug(h) for h in re.findall(r"^#+ (.+)$", document.read_text(), re.MULTILINE)}


def _labels() -> set[str]:
    """Every label SETUP.md's Dashboard section may put in backticks."""
    return {
        proxy.TAB_SERVICES_LABEL,
        proxy.TAB_DISCOVERY_LABEL,
        proxy.FILTER_LABEL,
        proxy.START_ALL_LABEL,
        *proxy.CONTROL_NEXT,
        proxy.CATALOG_LOAD_AGAIN,
        proxy.CATALOG_VIEW,
        proxy.HISTORY_LABEL,
        proxy.HISTORY_SEND,
        proxy.FREE_LABEL,
        proxy.EDIT_LABEL,
        proxy.EDIT_HEADING,
        proxy.REMOVE_LABEL,
        proxy.REMOVE_CONFIRM_LABEL + "<name>",
        proxy.REMOVE_CANCEL_LABEL,
        proxy.EMPTY_CARD_BUTTON,
        proxy.SOURCE_LABEL,
        *proxy.SOURCE_LABELS.values(),
        proxy.CONTEXTS_HEADING,
        proxy.CONTEXT_CONFIRM_LABEL + "<name>",
        proxy.BATCH_SELECT_ALL,
        proxy.PRESS_CHECK_LABEL.replace("{n}", "<n>"),
        proxy.PRESS_ADD_LABEL.replace("{n}", "<n>"),
        proxy.ADDRESS_LIST_LINES_LABEL,
        proxy.ADDRESS_LIST_CHECK_LABEL,
        proxy.ADDRESS_LIST_PORTS_LABEL,
        proxy.ADDRESS_LIST_ADD_LABEL.replace("{n}", "<n>"),
        proxy.ADD_SUMMARY,
        proxy.ACCESS_LABEL,
        proxy.ACCESS_READ_ONLY,
        proxy.ACCESS_READ_WRITE,
        proxy.WRITE_CONFIRM_LABEL,
        *BUTTON_TEXT,
    }


def test_setup_has_one_dashboard_heading():
    """Fails if SETUP.md lacks the level-2 Dashboard heading or has a second one."""
    assert [
        line
        for line in SETUP.splitlines()
        if line.startswith("#") and line.lstrip("#").strip() in ("Dashboard", "Dashboard pages")
    ] == ["## Dashboard"]


def test_the_dashboard_names_each_page_in_tab_order():
    """Fails if the section's page headings differ from the tab labels or their order."""
    assert [line for line in _dashboard().splitlines() if line.startswith("### ")] == [
        f"### `{proxy.TAB_SERVICES_LABEL}`",
        f"### `{proxy.TAB_DISCOVERY_LABEL}`",
    ]


def test_every_page_lists_its_controls():
    """Fails if a page lists no control or a control line lacks its description."""
    for section in _dashboard().split("\n### ")[1:]:
        bullets = [line for line in section.splitlines() if line.startswith("- `")]
        assert bullets
        assert [line for line in bullets if not re.fullmatch(r"- `[^`]+`.*: .+", line)] == []


def test_the_services_page_has_a_recent_calls_entry():
    """Fails if the services page's list drops the recent calls entry or its send again control."""
    services = _dashboard().split("\n### ")[1].splitlines()
    entries = [line for line in services if line.startswith(f"- `{proxy.HISTORY_LABEL}`: ")]
    assert len(entries) == 1
    assert f"`{proxy.HISTORY_SEND}`" in entries[0]


def test_every_dashboard_label_is_a_page_label():
    """Fails if the section puts in backticks a text that is not a page label."""
    assert [s for s in re.findall(r"`([^`]+)`", _dashboard()) if s not in _labels()] == []


def test_the_plain_button_texts_are_on_the_page():
    """Fails if a literal button or heading text is no longer in page.py."""
    for label in BUTTON_TEXT:
        assert f">{label}<" in PAGE_SOURCE or f'"{label}</button>' in PAGE_SOURCE, label


def test_the_dashboard_covers_register_browse_compose_and_send():
    """Fails if the section stops covering registering, browsing, composing or sending."""
    flat = " ".join(_dashboard().split())
    for phrase in (
        "Kubernetes services and URL services",
        "OpenAPI endpoints",
        "compose a request",
        "send it",
    ):
        assert phrase in flat


def test_the_dashboard_links_to_the_setup_walkthrough():
    """Fails if the section's link does not lead to SETUP.md's one walkthrough heading."""
    assert LINK.findall(_dashboard()) == [("", _slug(WALKTHROUGH))]
    assert SETUP.count(f"\n## {WALKTHROUGH}\n") == 1
    assert _slug(WALKTHROUGH) in {
        _slug(line[3:]) for line in SETUP.splitlines() if line.startswith("## ")
    }


def test_every_relative_link_in_setup_resolves():
    """Fails if a SETUP.md link names a missing file or a heading anchor the file lacks."""
    document = ROOT / "docs" / "SETUP.md"
    links = LINK.findall(SETUP)
    assert links
    for path, anchor in links:
        target = document.parent / path if path else document
        assert target.is_file(), path
        assert not anchor or anchor in _anchors(target), anchor


def _link_problems(text: str, root: Path = ROOT) -> list[str]:
    """"address: problem" of each README link that does not lead to a file, and section, that root
    carries, at the file's address under the declared home page. A link with no path stays within
    the README; the picture alone is served raw."""
    found = []
    for path, anchor in LINK.findall(text):
        start = f"{DECLARED_HOME}/{'raw' if path == PICTURE_ADDRESS else 'blob'}/"
        branch, _, name = path.removeprefix(start).partition("/")
        target = root / (name if path else "README.md")
        if path and not path.startswith(start):
            found.append(f"{path}: not a file under the home page")
        elif path and branch != BRANCH:
            found.append(f"{path}: another branch")
        elif not target.is_file():
            found.append(f"{path}: not carried")
        elif anchor and anchor not in _anchors(target):
            found.append(f"{path}#{anchor}: no such section")
    return found


def test_every_readme_link_is_a_file_address_under_the_home_page():
    """Fails if a README.md link is relative, names another home page or branch, or leads to a
    missing file or section, or if the link pattern skips one."""
    assert len(LINK.findall(README)) == README.count("](") > 0
    assert _link_problems(README) == []


@pytest.mark.parametrize(
    ("address", "problem"),
    [
        (SETUP_ADDRESS, None),
        (f"{SETUP_ADDRESS}#settings", None),
        (PICTURE_ADDRESS, None),
        ("#links", None),
        ("docs/SETUP.md", "not a file under the home page"),
        (SETUP_ADDRESS.replace(HOME_PAGE, f"{HOME_PAGE}-old"), "not a file under the home page"),
        (SETUP_ADDRESS.replace("/blob/", "/raw/"), "not a file under the home page"),
        (SETUP_ADDRESS.replace(f"/{BRANCH}/", "/other/"), "another branch"),
        (SETUP_ADDRESS.replace("SETUP", "GONE"), "not carried"),
        (f"{SETUP_ADDRESS}#gone", "no such section"),
        ("#gone", "no such section"),
    ],
)
def test_the_link_check_names_each_problem(address, problem):
    """Fails if a good README link is refused or a bad one passes or is misnamed."""
    expected = [f"{address}: {problem}"] if problem else []
    assert _link_problems(f"See [it]({address}).") == expected


def test_the_slug_matches_github_for_punctuation():
    """Fails if the slug helper keeps punctuation or does not hyphenate spaces."""
    assert _slug("Choose access, and confirm it!") == "choose-access-and-confirm-it"
    assert _slug(WALKTHROUGH) == "managing-services-from-the-dashboard"


def test_the_dashboard_does_not_copy_the_walkthrough():
    """Fails if the section gains numbered lines or bold step names."""
    assert [line for line in _dashboard().splitlines() if line[:1].isdigit()] == []
    assert "**" not in _dashboard()


def _picture_problem(address: str, root: Path = ROOT) -> str | None:
    """Why the address is not a stored image under the declared home page; None if it is one."""
    raw = f"{DECLARED_HOME}/raw/{BRANCH}/"
    if not address.startswith(raw):
        return "outside the home page"
    stored = root / address.removeprefix(raw)
    if not stored.is_file():
        return "not stored"
    data = stored.read_bytes()
    size = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if not data.startswith(PNG_START) or 0 in size:
        return "not an image"
    return None


def test_the_readme_opens_with_one_centred_header():
    """Fails if README.md's first block is not the one centred header, if that header loses, moves
    or doubles a part, or if the mark's address does not serve the approved file."""
    assert HEADER.fullmatch(README.split("\n\n", 1)[0])
    assert README.count("<div") == 1
    # The header's family badge and the How it works picture.
    assert README.count("<picture") == README.count("<source") == 2
    assert _picture_problem(MARK_ADDRESS) is None
    assert hashlib.sha256((ROOT / MARK).read_bytes()).hexdigest() == MARK_SHA256


@pytest.mark.parametrize(
    ("address", "sha256"),
    [(BADGE_LIGHT_ADDRESS, BADGE_LIGHT_SHA256), (BADGE_DARK_ADDRESS, BADGE_DARK_SHA256)],
)
def test_each_badge_address_names_its_approved_file(address, sha256):
    """Fails if a badge address leaves the declared home page or the branch, is shown twice, or
    names a file that is missing, no PNG or not the approved one."""
    assert README.count(address) == 1
    assert _picture_problem(address) is None
    stored = ROOT / address.removeprefix(f"{DECLARED_HOME}/raw/{BRANCH}/")
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == sha256


def _decoded_size(data: bytes) -> tuple[int, int]:
    """The width and height of an 8-bit RGB PNG, after reading its every chunk and pixel row."""
    assert data.startswith(PNG_START)
    chunks, at = [], 8
    while at < len(data):
        end = at + 8 + int.from_bytes(data[at : at + 4], "big")
        kind, body = data[at + 4 : at + 8], data[at + 8 : end]
        assert zlib.crc32(kind + body) == int.from_bytes(data[end : end + 4], "big")
        chunks.append((kind, body))
        at = end + 4
    assert chunks[-1] == (b"IEND", b"")
    head = chunks[0][1]
    assert head[8:] == b"\x08\x02\0\0\0"  # 8 bits, RGB, not interlaced
    width, height = int.from_bytes(head[:4], "big"), int.from_bytes(head[4:8], "big")
    rows = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
    assert len(rows) == height * (1 + 3 * width)
    assert max(rows[:: 1 + 3 * width]) <= 4  # each row opens with one of PNG's five filters
    return width, height


def test_the_readme_shows_one_picture_right_above_the_first_section():
    """Fails if the picture is lost, moved, doubled or not a whole image of the size its command
    declares, or its alt text is not that of a fuller example on the services the command stages."""
    assert README.count("![") == 1
    # The mark and the three badges in the header, and the How it works picture.
    assert README.lower().count("<img") == 5
    picture = README.split("\n\n## ", 1)[0].split("\n\n")[-1]
    alt, address = re.fullmatch(r"!\[([^\]]+)\]\(([^)\s]+)\)", picture).groups()
    first, second, third = script.DEMO
    assert alt == (
        f"A fuller example on invented services: the services list with {first}, {second} and "
        f"{third} answering, above the API viewer for {first} with one call answered"
    )
    assert address == PICTURE_ADDRESS
    assert _picture_problem(address) is None
    width, height = _decoded_size((ROOT / PICTURE).read_bytes())
    assert {"width": width, "height": height} == script.PICTURE_SIZE


def test_the_decode_refuses_a_damaged_picture():
    """Fails if a picture cut short, or with one byte changed, still decodes."""
    whole = (ROOT / PICTURE).read_bytes()
    middle = len(whole) // 2
    changed = whole[:middle] + bytes([whole[middle] ^ 1]) + whole[middle + 1 :]
    for damaged in (whole[:middle], whole[:-12], changed):
        with pytest.raises(AssertionError):
            _decoded_size(damaged)


@pytest.mark.parametrize(
    ("address", "content", "problem"),
    [
        (PICTURE_ADDRESS, PNG_START + b"\0\0\0\1" * 2, None),
        (PICTURE_ADDRESS.replace(HOME_PAGE, f"{HOME_PAGE}-old"), b"", "outside the home page"),
        (f"https://example.com/{PICTURE}", b"", "outside the home page"),
        (PICTURE_ADDRESS.replace("readme-demo", "other"), b"", "not stored"),
        (PICTURE_ADDRESS, b"<html>not a picture</html>", "not an image"),
        (PICTURE_ADDRESS, PNG_START, "not an image"),
        (PICTURE_ADDRESS, PNG_START + bytes(8), "not an image"),
    ],
)
def test_the_picture_check_names_each_problem(address, content, problem, tmp_path):
    """Fails if an outside address, a missing file or a file that is no image passes."""
    (tmp_path / "docs").mkdir()
    (tmp_path / PICTURE).write_bytes(content)
    assert _picture_problem(address, tmp_path) == problem
