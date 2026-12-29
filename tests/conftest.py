import contextlib
import socket
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright

from darkboard.web import create_app

# Chromium refuses these ports with net::ERR_UNSAFE_PORT (net/base/port_util.cc).
# Only the entries above 1024 can be handed out as an ephemeral port.
_BROWSER_BLOCKED_PORTS = (
    {
        1719,
        1720,
        1723,
        2049,
        3659,
        4045,
        4190,
        5060,
        5061,
        6000,
        6566,
    }
    | set(range(6665, 6670))
    | {6679, 6697, 10080}
)


def free_port() -> int:
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in _BROWSER_BLOCKED_PORTS:
            return port


@contextlib.contextmanager
def app_server(data_dir: Path, *, benchmark_catalog: Path | None = None) -> Iterator[str]:
    data_dir.mkdir(parents=True, exist_ok=True)
    port = free_port()
    app = create_app(data_dir=data_dir, benchmark_catalog=benchmark_catalog)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            if not thread.is_alive():
                raise RuntimeError("Darkboard test server stopped during startup")
            threading.Event().wait(0.01)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def wait_for_server(url: str, timeout: float = 10.0) -> None:
    pause = threading.Event()
    waited = 0.0
    while waited < timeout:
        try:
            with urllib.request.urlopen(url, timeout=0.5):
                return
        except OSError:
            pause.wait(0.05)
            waited += 0.05
    raise RuntimeError(f"Server did not start at {url}")


@pytest.fixture
def live_server(tmp_path: Path) -> Iterator[str]:
    with app_server(tmp_path / "var") as url:
        yield url


@pytest.fixture
def benchmark_live_server(tmp_path: Path) -> Iterator[str]:
    catalog = Path(__file__).parent / "fixtures" / "benchmarks.json"
    with app_server(tmp_path / "var", benchmark_catalog=catalog) as url:
        yield url


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel="msedge", headless=True)
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    yield page
    page.close()
