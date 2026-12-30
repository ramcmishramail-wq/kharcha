"""Every page, on a wide and a narrow screen, in both colour schemes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from playwright.sync_api import Browser

AXE = Path(__file__).parents[1] / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
PAGES = [
    "",
    "transactions",
    "year",
    "budgets",
    "coming-up",
    "goals",
    "net-worth",
    "import",
    "rules",
    "setup",
]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [1280, 360])
def test_accessible_and_fits(
    browser: Browser, demo_site: str, width: int, scheme: Literal["light", "dark"]
) -> None:
    context = browser.new_context(
        viewport={"width": width, "height": 800},
        color_scheme=scheme,
        reduced_motion="reduce",
        bypass_csp=True,
    )
    page = context.new_page()
    problems = []
    for path in PAGES:
        page.goto(f"{demo_site}/{path}")
        page.wait_for_load_state("networkidle")
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        if overflow > 0:
            problems.append(f"/{path}: {overflow}px wider than the screen")
        page.add_script_tag(path=AXE)
        for violation in page.evaluate("axe.run().then((result) => result.violations)"):
            node = violation["nodes"][0]
            problems.append(f"/{path}: {violation['id']}: {node['html'][:140]}")
    context.close()
    assert problems == []
