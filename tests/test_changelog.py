"""CHANGELOG.md's one release is the version the package states, its links lead to files the source
package carries, and the built wheel names the author."""

import re
import tarfile
from pathlib import Path

from test_built_wheel import _build, _dist_info
from test_readme_dashboard_docs import LINK, _link_problems

from portdeck import __version__

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_the_one_release_heading_is_the_packages_version():
    """Fails if the release heading differs from the version src/portdeck/__init__.py states."""
    assert re.findall(r"^## (.+)$", CHANGELOG, re.MULTILINE) == [__version__]


def test_every_changelog_address_is_a_file_the_source_package_carries(tmp_path):
    """Fails if an address stands outside a link, leaves the declared home page or leads to a file
    or section the source package lacks, or if the package lacks the changelog."""
    assert len(LINK.findall(CHANGELOG)) == CHANGELOG.count("](") == CHANGELOG.count("://") > 0
    with tarfile.open(_build(ROOT, tmp_path, "sdist")) as archive:
        archive.extractall(tmp_path / "unpacked", filter="data")
    [top] = (tmp_path / "unpacked").iterdir()
    assert (top / "CHANGELOG.md").read_text(encoding="utf-8") == CHANGELOG
    assert _link_problems(CHANGELOG, top) == []


def test_the_built_wheel_names_the_author_without_an_email_address(tmp_path):
    """Fails if the built metadata names another author or carries an author email address."""
    metadata = _dist_info(_build(ROOT, tmp_path))[0]
    assert metadata.get_all("Author") == ["pyultrasync"]
    assert "Author-email" not in metadata
