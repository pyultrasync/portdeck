"""The built wheel, installed away from the source tree, has the command, the page and the viewer,
and carries the licence terms of portdeck and of that viewer and README.md as its description.

The wheel is built once, offline, by the locked hatchling, and installed by uv into a fresh
environment in a temporary directory. The gate's third-party packages are lent to it by one .pth
line; Python reads no .pth file inside a directory added that way, so the gate's editable
install of portdeck stays out of reach.

The source package is built the same way. It leaves out the repository's working files, and a
wheel built from its unpacked copy alone is complete."""

import email
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import venv
import zipfile
from pathlib import Path

import pytest
from test_declarations import BRANCH, HOME_PAGE, ISSUES
from test_readme_dashboard_docs import OUTSIDE_LINKS, _link_problems

from portdeck import __version__

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "src" / "portdeck" / "viewer" / "standalone.js"
# Named here, never read from pyproject.toml, so dropping a file or its entry fails the check.
LICENCE_FILES = ("LICENSE", "src/portdeck/viewer/LICENSE")
# What the source package must leave out and, beside the code and licences, must carry.
WORKING_FILES = ("tests",)
GUIDES = ("README.md", "docs/DESIGN.md", "docs/SETUP.md")
# The agent skill and the How it works pictures the README names: in the source package,
# never in the wheel.
README_FILES = (
    ".claude/skills/portdeck/SKILL.md",
    ".claude/skills/portdeck/LICENSE",
    "docs/how-it-works-light.svg",
    "docs/how-it-works-dark.svg",
)
# The bytes of https://www.apache.org/licenses/LICENSE-2.0.txt.
APACHE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
BUILD = """
import os, sys
from hatchling import build

os.chdir(sys.argv[1])
{"wheel": build.build_wheel, "sdist": build.build_sdist}[sys.argv[3]](sys.argv[2])
"""
PROBE = """
import hashlib, json, socket
from pathlib import Path

def refuse(*args):
    raise AssertionError("the check opened a listening socket")

socket.socket.listen = refuse

from starlette.testclient import TestClient
import portdeck
from portdeck.proxy import build_app
from portdeck.settings import Settings

app = build_app((), Settings(port=9123, registry_path=Path("unread-services.toml")))
client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
page = client.get("/")
viewer = client.get("/viewer/standalone.js", headers={"sec-fetch-site": "same-origin"})
print(json.dumps({
    "package": portdeck.__file__,
    "page": [page.status_code, "/viewer/standalone.js" in page.text],
    "viewer": [viewer.status_code, hashlib.sha256(viewer.content).hexdigest()],
}))
"""


def _run(argv: list, cwd: Path) -> str:
    """One command's stdout, run in cwd with a home there and no PORTDECK_ or PYTHON setting."""
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd)}
    done = subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=50, check=False
    )
    assert done.returncode == 0, f"{argv}\n{done.stdout}{done.stderr}"
    return done.stdout


def _build(source: Path, base: Path, target: str = "wheel") -> Path:
    """The one wheel, or the one sdist, built offline from source, in base / "dist"."""
    _run([sys.executable, "-I", "-c", BUILD, source, base / "dist", target], base)
    [built] = (base / "dist").iterdir()
    return built


def _dist_info(wheel: Path) -> tuple:
    """(the wheel's parsed METADATA, {path under .dist-info/licenses/: its bytes})."""
    with zipfile.ZipFile(wheel) as archive:
        [name] = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        folder = name.removesuffix("METADATA") + "licenses/"
        licences = {
            n.removeprefix(folder): archive.read(n)
            for n in archive.namelist()
            if n.startswith(folder)
        }
        return email.message_from_bytes(archive.read(name)), licences


def _description(wheel: Path) -> tuple:
    """(the media type, the text) of the long description in the wheel's METADATA."""
    metadata = _dist_info(wheel)[0]
    media_type = metadata.get("Description-Content-Type", "").split(";")[0].strip()
    text = metadata.get_payload(decode=True).decode("utf-8")
    return media_type, text.replace("\r\n", "\n").strip()


def _licence_problems(wheel: Path) -> list:
    """What the wheel lacks of its licence declaration and its two licence files; [] if nothing."""
    metadata, licences = _dist_info(wheel)
    problems = []
    if metadata.get_all("License-Expression") != ["Apache-2.0"]:
        problems.append("License-Expression is not Apache-2.0")
    for path in LICENCE_FILES:
        if path not in metadata.get_all("License-File", []):
            problems.append(f"no License-File entry: {path}")
        if not licences.get(path, b"").strip():
            problems.append(f"missing or empty: {path}")
    return problems


@pytest.fixture(scope="module")
def wheel(tmp_path_factory):
    """The wheel built from this source tree."""
    return _build(ROOT, tmp_path_factory.mktemp("wheel").resolve())


@pytest.fixture(scope="module")
def unpacked(tmp_path_factory):
    """The one top folder of the source package built from this tree, unpacked outside it."""
    base = tmp_path_factory.mktemp("sdist").resolve()
    with tarfile.open(_build(ROOT, base, "sdist")) as archive:
        archive.extractall(base / "unpacked", filter="data")
    [top] = (base / "unpacked").iterdir()
    return top


@pytest.fixture(scope="module")
def installed(wheel, tmp_path_factory):
    """(the fresh environment, an empty working directory, the wheel's metadata version)."""
    base = tmp_path_factory.mktemp("built-wheel").resolve()
    work = base / "work"
    work.mkdir()
    version = _dist_info(wheel)[0]["Version"]
    fresh = base / "env"
    venv.create(fresh, symlinks=True)
    python = fresh / "bin" / "python"
    install = ["uv", "pip", "install", "--offline", "--no-cache", "--no-config", "--no-deps"]
    _run([*install, "--python", python, wheel], work)
    [packages] = fresh.glob("lib/python*/site-packages")
    (packages / "gate.pth").write_text(sysconfig.get_path("purelib") + "\n")
    return fresh, work, version


def test_the_installed_command_reports_the_wheels_version(installed):
    """Fails if the wheel lacks the command entry, or if its metadata or its command reports a
    version other than the one src/portdeck/__init__.py states."""
    fresh, work, version = installed
    assert version == __version__
    assert _run([fresh / "bin" / "portdeck", "--version"], work) == f"portdeck {version}\n"
    assert _run([fresh / "bin" / "portdeck", "--help"], work).startswith("usage: portdeck")


def test_the_installed_package_serves_the_page_and_the_packaged_viewer(installed):
    """Fails if the wheel lacks the viewer file or the source tree answers in its place."""
    fresh, work, _ = installed
    answer = json.loads(_run([fresh / "bin" / "python", "-I", "-c", PROBE], work))
    assert Path(answer["package"]).resolve().is_relative_to(fresh)
    assert answer["page"] == [200, True]
    assert answer["viewer"] == [200, hashlib.sha256(VIEWER.read_bytes()).hexdigest()]


def test_the_wheel_declares_apache_and_carries_both_licence_files(wheel):
    """Fails if the declaration, either licence file or its entry is missing, or the text differs."""
    assert _licence_problems(wheel) == []
    assert hashlib.sha256(_dist_info(wheel)[1]["LICENSE"]).hexdigest() == APACHE_SHA256


def test_the_wheel_carries_the_readme_as_its_markdown_description(wheel):
    """Fails if the metadata's description is not README.md's text or is not typed as Markdown."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert _description(wheel) == ("text/markdown", readme.strip())


def test_the_wheel_links_the_home_page_and_the_issue_tracker(wheel):
    """Fails if the metadata lacks either link or gives another address for it."""
    links = _dist_info(wheel)[0].get_all("Project-URL", [])
    assert {f"Homepage, {HOME_PAGE}", f"Issues, {ISSUES}"} <= set(links)


@pytest.mark.parametrize("missing", LICENCE_FILES)
def test_the_licence_check_fails_on_a_wheel_built_without_one_file(missing, tmp_path):
    """Fails if a wheel built from a tree lacking one licence file passes the licence check."""
    tree = tmp_path / "tree"
    shutil.copytree(ROOT / "src", tree / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy(ROOT / name, tree / name)
    (tree / missing).unlink()
    assert _licence_problems(_build(tree, tmp_path)) == [
        f"no License-File entry: {missing}",
        f"missing or empty: {missing}",
    ]


def test_the_wheel_carries_only_the_package(wheel):
    """Fails if a repository file, such as a maintainer script, the agent skill or a picture,
    gets into the wheel."""
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    tops = {name.split("/", 1)[0] for name in names}
    assert tops == {"portdeck", f"portdeck-{__version__}.dist-info"}
    assert [name for name in names if name.endswith(README_FILES)] == []


def test_the_source_package_leaves_out_the_working_files(unpacked):
    """Fails if anything under tests/ is in the package."""
    assert [name for name in WORKING_FILES if (unpacked / name).exists()] == []


def test_the_source_package_carries_the_code_the_licences_and_the_guides(unpacked):
    """Fails if a module, the viewer, a licence file, the README, a guide, the agent skill or a
    How it works picture is missing or differs."""
    modules = [str(p.relative_to(ROOT)) for p in (ROOT / "src" / "portdeck").rglob("*.py")]
    assert "src/portdeck/cli.py" in modules
    carried = [*modules, str(VIEWER.relative_to(ROOT)), *LICENCE_FILES, *GUIDES, *README_FILES]
    for name in carried:
        assert (unpacked / name).is_file(), name
        assert (unpacked / name).read_bytes() == (ROOT / name).read_bytes(), name


def test_the_source_package_carries_every_file_the_readme_links_to(unpacked):
    """Fails if a README link leads to a file or section the source package lacks, or if the check
    passes a link to a file the package leaves out."""
    readme = (unpacked / "README.md").read_text(encoding="utf-8")
    assert set(_link_problems(readme, unpacked)) <= OUTSIDE_LINKS
    for name in ("tests/conftest.py",):
        address = f"{HOME_PAGE}/blob/{BRANCH}/{name}"
        assert _link_problems(f"[it]({address})", unpacked) == [f"{address}: not carried"]


def test_a_wheel_built_from_the_source_package_alone_is_complete(unpacked, wheel, tmp_path):
    """Fails if that wheel lacks the viewer or a licence file, or its files or its description are
    not those of the wheel built from this tree."""
    rebuilt = _build(unpacked, tmp_path)
    assert _licence_problems(rebuilt) == []
    assert _description(rebuilt) == _description(wheel)
    with zipfile.ZipFile(rebuilt) as ours, zipfile.ZipFile(wheel) as direct:
        assert ours.read("portdeck/viewer/standalone.js") == VIEWER.read_bytes()
        assert ours.read("portdeck/viewer/LICENSE").strip()
        assert sorted(ours.namelist()) == sorted(direct.namelist())


def test_the_lockfile_agrees_with_the_manifest(tmp_path):
    """Fails if uv.lock is stale, such as when it records a version for portdeck itself."""
    check = ["uv", "lock", "--check", "--offline", "--no-cache", "--no-config"]
    _run([*check, "--python", sys.executable, "--project", ROOT], tmp_path)
