"""docs/SETUP.md's two service kinds section is held true here."""

from pathlib import Path

from portdeck.forward import REASON_ANSWERED, REASON_NOT_ANSWERING
from portdeck.proxy import (
    ADDRESS_ANSWERING,
    ADDRESS_NOT_ANSWERING,
    ADDRESS_REFUSED,
    ADDRESS_REFUSED_STATUS,
    FORWARD_PHRASES,
    REQUEST_DROP,
    REQUEST_DROP_PREFIXES,
    REQUEST_HEADER,
    REQUEST_KEEP,
    REQUEST_KEEP_PREFIX,
    SPEC_REDIRECTS_MAX,
    TOKEN_HEADER,
)
from portdeck.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / "docs" / "SETUP.md").read_text()
HEADING = "Two kinds of service"
KUBECTL_ONLY = "`kubectl` is needed only for Kubernetes services, and a URL service needs none"
DENY_LIMIT = (
    "The deny list guards what portdeck starts, not what you start: it is matched only "
    "against a Kubernetes service's context before portdeck runs `kubectl`, so it never "
    "covers a URL service or whatever answers at its address."
)
DROPPED = (
    "cookie",
    TOKEN_HEADER,
    REQUEST_HEADER,
    "origin",
    "referer",
    "proxy-authorization",
    "forwarded",
)


def _section(heading):
    return SETUP.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def _flat(text):
    return " ".join(text.split())


def test_the_guide_names_both_kinds():
    """Fails if the section is missing, repeated or stops naming either kind."""
    assert SETUP.count(f"\n## {HEADING}\n") == 1
    assert "**Kubernetes service**" in _section(HEADING)
    assert "**URL service**" in _section(HEADING)


def test_the_kinds_example_loads_one_of_each(tmp_path):
    """Fails if the section's example stops loading as one service of each kind."""
    section = _section(HEADING)
    assert section.count("```toml\n") == 1
    block = section.split("```toml\n", 1)[1].split("```", 1)[0]
    path = tmp_path / "services.toml"
    path.write_text(block)
    services = load_registry(path)
    assert [s.name for s in services] == ["demo-orders", "demo-ledger"]
    assert [s.address is None for s in services] == [True, False]
    assert services[1].address == "http://127.0.0.1:18090"
    assert services[0].context == "demo-cluster"


def test_kubectl_is_needed_only_for_kubernetes_services():
    """Fails if Requirements stops saying a URL service needs no kubectl."""
    assert KUBECTL_ONLY in _flat(_section("Requirements"))


def test_the_deny_limit_sentence_is_present():
    """Fails if the guide stops stating what the deny list does not cover."""
    assert DENY_LIMIT in _flat(SETUP)


def test_redirects_and_certificates_are_stated():
    """Fails if the redirect or certificate behaviour is no longer stated."""
    flat = _flat(_section(HEADING))
    assert "The relay hands a redirect back as it came, unfollowed." in flat
    assert "Certificates are always verified" in flat
    assert (
        "A document request follows a redirect only to the same scheme, host and port, at most "
        f"{SPEC_REDIRECTS_MAX} times; any other redirect is refused with one line naming where "
        "it pointed."
    ) in flat


def test_the_passed_and_dropped_headers_are_named():
    """Fails if a header the relay keeps or drops is not named in the section."""
    lower = _flat(_section(HEADING)).lower()
    for name in sorted(REQUEST_KEEP):
        assert f"`{name}`" in lower
    assert f"`{REQUEST_KEEP_PREFIX}*`" in lower
    for name in DROPPED:
        assert name in REQUEST_DROP and f"`{name}`" in lower
    for prefix in REQUEST_DROP_PREFIXES:
        assert f"`{prefix}*`" in lower


def test_when_an_address_is_checked_is_stated():
    """Fails if the section stops saying when an address is checked and refused."""
    flat = _flat(_section(HEADING))
    refusal = ADDRESS_REFUSED.format(name="<name>", address="<address>")
    for text in (
        "check every URL service once at launch",
        "each page load checks every URL service once",
        f"{ADDRESS_REFUSED_STATUS} and `" + refusal + "`",
        "No timer re-checks it",
        "`portdeck serve` checks no address",
    ):
        assert text in flat


def test_the_row_states_name_the_code_phrases():
    """Fails if a state phrase or reason in the code differs from the section's."""
    flat = _flat(_section(HEADING))
    for text in (
        ADDRESS_ANSWERING,
        ADDRESS_NOT_ANSWERING,
        REASON_ANSWERED,
        REASON_NOT_ANSWERING,
        FORWARD_PHRASES["running"],
        FORWARD_PHRASES["retrying"],
        FORWARD_PHRASES["needs-login"],
        FORWARD_PHRASES["denied"],
    ):
        assert f"`{text}`" in flat


def test_the_stale_address_refusal_is_gone():
    """Fails if a stale refusal or hand-edit line returns, or the Address (URL) pointer goes."""
    assert "until they learn it" not in SETUP
    assert (
        "the page adds one from its `Address (URL)` source"
        in _flat(_section("The services file"))
    )
    assert "the page's add service control refuses" not in _flat(SETUP)
