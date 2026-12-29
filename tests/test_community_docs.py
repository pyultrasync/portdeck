"""SECURITY.md and CONTRIBUTING.md agree with the setup guide, CI, the declared home page and the
source package."""

import re

import pytest
import test_built_wheel
from test_declarations import DECLARED_HOME
from test_readme_dashboard_docs import LINK, _link_problems
from test_setup_doc import ROOT, SETUP, _blocks, _ci_run_steps, _gate

SECURITY = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
CONTRIBUTING = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
GUIDES = {"SECURITY.md": SECURITY, "CONTRIBUTING.md": CONTRIBUTING}
PRIVATE_REPORT = f"{DECLARED_HOME}/security/advisories/new"
ISSUES = f"{DECLARED_HOME}/issues"
# Any address with a scheme, and any e-mail or git@ address.
ADDRESS = re.compile(r"[^\s<>()\[\]`]+(?:://|@)[^\s<>()\[\]`]+")
# The source package, built and unpacked by the fixture the package checks use.
unpacked = test_built_wheel.unpacked


def test_the_security_policy_says_how_to_report_in_private_and_what_gets_a_fix():
    """Fails if SECURITY.md drops the private page, the no-public-issue line or the versions."""
    assert f"\n<{PRIVATE_REPORT}>\n" in SECURITY
    assert "\nPlease do not open a public issue for a vulnerability.\n" in SECURITY
    assert "\nOnly the latest release gets security fixes. " in SECURITY


def test_the_contributor_guide_says_where_to_report_a_problem():
    """Fails if CONTRIBUTING.md drops the issues page."""
    assert f"\n<{ISSUES}>\n" in CONTRIBUTING


def test_the_contributor_guides_checks_are_those_of_the_setup_guide_and_ci():
    """Fails if a check command is missing from, or differs in, any of the three."""
    [block] = _blocks(CONTRIBUTING, "sh")
    commands = block.splitlines()
    assert commands
    assert commands == _gate(SETUP)
    assert commands == _ci_run_steps()


@pytest.mark.parametrize("name", GUIDES)
def test_every_address_is_under_the_declared_home_page(name):
    """Fails if a file names an address outside pyproject.toml's home page, or an e-mail."""
    addresses = ADDRESS.findall(GUIDES[name])
    assert addresses
    assert [a for a in addresses if not a.startswith(f"{DECLARED_HOME}/")] == []


@pytest.mark.parametrize("name", GUIDES)
def test_the_source_package_carries_each_guide_and_every_file_it_links_to(name, unpacked):
    """Fails if the package lacks the guide, or a file or section it links to, or if the guide
    names a file's address outside a link."""
    text = GUIDES[name]
    assert (unpacked / name).read_text(encoding="utf-8") == text
    assert len(LINK.findall(text)) == text.count("](") == text.count("/blob/") > 0
    assert _link_problems(text, unpacked) == []
