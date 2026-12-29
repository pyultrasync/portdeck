"""Stage a few invented services in a throwaway home and take one picture of portdeck with them:
the services list above the API viewer, after a call sent from the viewer was answered.

    uv run --with playwright python scripts/readme_demo_picture.py

Once only, before the first run, install the browser it drives:

    uv run --with playwright playwright install chromium

The picture is written to `readme-demo.png` at the repository root, replacing an earlier one
(git ignores it). Port 8790 and every port in DEMO must be free."""

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from portdeck import page, ports
from portdeck.settings import DEFAULT_PORT

ROOT = Path(__file__).resolve().parents[1]
PICTURE = ROOT / "readme-demo.png"
PICTURE_SIZE = {"width": 1440, "height": 1200}
# Each invented service: its stand-in's port, then its endpoints, path to summary and answer.
# The first endpoint of the first service is the one the picture calls.
DEMO = {
    "demo-orders": (
        9100,
        {
            "/orders.json": (
                "List orders",
                [
                    {"id": 1001, "item": "Blue kettle", "status": "packed"},
                    {"id": 1002, "item": "Desk lamp", "status": "sent"},
                ],
            ),
            "/orders/1001.json": (
                "Read one order",
                {"id": 1001, "item": "Blue kettle", "status": "packed"},
            ),
            "/orders/summary.json": ("Count orders by status", {"packed": 1, "sent": 1}),
        },
    ),
    "demo-inventory": (
        9101,
        {
            "/items.json": ("List items", [{"item": "Blue kettle", "left": 12}]),
            "/items/low.json": ("List items running low", [{"item": "Desk lamp", "left": 2}]),
        },
    ),
    "demo-shipping": (
        9102,
        {
            "/parcels.json": ("List parcels", [{"order": 1002, "carrier": "Demo Post"}]),
            "/carriers.json": ("List carriers", [{"name": "Demo Post", "days": 3}]),
        },
    ),
}
PORTDECK = (sys.executable, "-m", "portdeck.cli")
READY_SECONDS = 30
STOP_SECONDS = 10
INSTALL_HINT = (
    "Install the browser once with `uv run --with playwright playwright install chromium`, "
    "then run `uv run --with playwright python scripts/readme_demo_picture.py`."
)


class Failure(RuntimeError):
    """The picture could not be taken; str(error) is what to show."""


def demo_files() -> dict[str, str]:
    """The demo's files, path to text: the services file, and one folder per service holding its
    API document and one file per endpoint, which a plain file server answers with."""
    files = {}
    tables = []
    for name, (port, endpoints) in DEMO.items():
        document = {
            "openapi": "3.1.0",
            "info": {"title": name, "version": "1"},
            "paths": {
                path: {"get": {"summary": summary, "responses": {"200": {"description": "OK"}}}}
                for path, (summary, _) in endpoints.items()
            },
        }
        files[f"{name}/openapi.json"] = json.dumps(document, indent=2)
        for path, (_, answer) in endpoints.items():
            files[name + path] = json.dumps(answer, indent=2)
        tables.append(
            "[[services]]\n"
            f'name = "{name}"\n'
            f'address = "http://{ports.LOOPBACK_HOST}:{port}"\n'
            'openapiPath = "/openapi.json"\n'
            'environment = "demo"\n'
            "readOnly = true\n"
        )
    files["services.toml"] = "\n".join(tables)
    return files


def place(base: Path, files: dict[str, str]) -> dict:
    """Write the demo folder in an otherwise empty home under `base`; the cwd and env every child
    process gets. The env is built from nothing, so no setting of the caller's reaches them."""
    home = base / "home"
    demo = home / "portdeck-demo"
    for name, text in files.items():
        path = demo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {
        "cwd": demo,
        "env": {
            "HOME": str(home),
            "PATH": os.defpath,
            "PYTHONPATH": str(ROOT / "src"),
            "PORTDECK_REGISTRY": "services.toml",
        },
    }


@contextmanager
def running(argv, where: dict, address: str):
    """Run `argv` until the body ends, entering the body once `address` answers."""
    with tempfile.TemporaryFile("w+") as log:
        process = subprocess.Popen(
            argv, **where, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            deadline = time.monotonic() + READY_SECONDS
            while process.poll() is not None or not ports.answers(address):
                if process.poll() is not None or time.monotonic() >= deadline:
                    log.seek(0)
                    raise Failure(
                        f"`{shlex.join(argv)}` did not answer at {address}; "
                        f"its output:\n{log.read()}"
                    )
                time.sleep(0.1)
            yield process
        finally:
            process.terminate()
            try:
                process.wait(STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def take(address: str) -> bytes:
    """Send one call from the API viewer in a browser; the picture of the page after it."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise Failure(INSTALL_HINT) from None
    called = next(iter(DEMO))
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            tab = browser.new_page(viewport=PICTURE_SIZE)
            tab.goto(address)
            for service, (_, endpoints) in DEMO.items():
                row = tab.locator(
                    "#portdeck-catalog tbody "
                    f'tr:has(td[data-col="service"][title="{service}"])'
                )
                row.locator('span[data-part="state"]', has_text=page.ADDRESS_ANSWERING).wait_for()
                row.locator(
                    'span[data-part="count"]', has_text=re.compile(rf"^{len(endpoints)}$")
                ).wait_for()
            tab.get_by_role("button", name=f"{page.CATALOG_VIEW} {called}", exact=True).click()
            viewer = tab.locator("#app")
            viewer.get_by_role("heading", name=called, exact=True).wait_for()
            # The viewer's request dialog fills the window, so the window is scrolled to the viewer
            # and is only as tall as what the list leaves of the picture.
            top = tab.locator(f"#{page.VIEWER_HEADING_ID}").evaluate(
                "(heading) => { heading.scrollIntoView(); return Math.round(window.scrollY); }"
            )
            tab.set_viewport_size({**PICTURE_SIZE, "height": PICTURE_SIZE["height"] - top})
            viewer.get_by_role("button", name="Test Request").first.click()
            dialog = tab.get_by_role("dialog")
            dialog.get_by_role("button", name="Send").first.click()
            dialog.get_by_text("200 OK").wait_for()
            dialog.get_by_text("Blue kettle").first.wait_for()
            return tab.screenshot(full_page=True, clip={"x": 0, "y": 0, **PICTURE_SIZE})
    except Error as error:
        raise Failure(f"the browser steps did not finish: {error}\n{INSTALL_HINT}") from None


def demo_picture(base: Path) -> bytes:
    """Run the demo under `base`; every process is stopped before this returns."""
    for needed in (*(port for port, _ in DEMO.values()), DEFAULT_PORT):
        if ports.held_on(needed) is not None:
            raise Failure(f"port {needed} is already in use; nothing was stopped")
    where = place(base, demo_files())
    address = f"http://{ports.LOOPBACK_HOST}:{DEFAULT_PORT}/"
    with ExitStack() as started:
        for name, (port, _) in DEMO.items():
            stand_in = [sys.executable, "-m", "http.server", str(port)]
            stand_in += ["--bind", ports.LOOPBACK_HOST, "--directory", name]
            started.enter_context(running(stand_in, where, f"http://{ports.LOOPBACK_HOST}:{port}"))
        started.enter_context(running([*PORTDECK, "up"], where, address))
        return take(address)


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="portdeck-readme-demo-") as base:
            image = demo_picture(Path(base))
        PICTURE.write_bytes(image)
    except Failure as error:
        print(f"readme_demo_picture: {error}", file=sys.stderr)
        return 1
    print(PICTURE)
    return 0


if __name__ == "__main__":
    # A plain `kill` then unwinds like Ctrl-C, so every process and the folder are cleaned up.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(main())
