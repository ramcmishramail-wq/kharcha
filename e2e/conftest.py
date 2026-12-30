"""A real server, a real browser, and a new database for every test."""

from __future__ import annotations

import os
import socket
import threading
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright

from kharcha.app import STATIC, create_app
from kharcha.config import Settings
from kharcha.demo import load_demo


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        # Set KHARCHA_CHROME to use a browser that is already installed.
        chrome = playwright.chromium.launch(executable_path=os.environ.get("KHARCHA_CHROME"))
        yield chrome
        chrome.close()


def _serve(database: Path, demo: bool) -> Iterator[str]:
    if not (STATIC / "index.html").exists():
        pytest.fail("Build the web app first: cd frontend && npm ci && npm run build")
    app = create_app(Settings(database=database))
    if demo:
        with app.state.sessions.begin() as session:
            load_demo(session, date.today())
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    yield f"http://localhost:{port}"
    server.should_exit = True
    thread.join()
    app.state.engine.dispose()


@pytest.fixture
def site(tmp_path: Path) -> Iterator[str]:
    yield from _serve(tmp_path / "empty.db", demo=False)


@pytest.fixture(scope="session")
def demo_site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    yield from _serve(tmp_path_factory.mktemp("demo") / "demo.db", demo=True)


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-IN")
    context.set_default_timeout(8_000)
    tab = context.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    tab.on(
        "console",
        # Chrome reports every refused request as an error, and 423 is how a locked file answers.
        lambda m: (
            problems.append(m.text) if m.type == "error" and "status of 423" not in m.text else None
        ),
    )
    yield tab
    context.close()
    assert problems == []
