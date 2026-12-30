"""The things a person comes to do, done the way they would do them."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from playwright.sync_api import Page, expect

SAMPLES = Path(__file__).parents[1] / "samples"


def import_sample(page: Page, name: str, count: int) -> None:
    page.locator("input[type=file]").set_input_files(SAMPLES / name)
    page.get_by_role("button", name=f"Import {count} transactions").click()
    expect(page.get_by_text(f"{count} transactions imported.")).to_be_visible()


def first_account(page: Page, site: str) -> None:
    page.goto(site)
    page.get_by_role("link", name="Import a statement").click()
    page.get_by_label("Name").fill("Savings")
    page.get_by_role("button", name="Save account").click()


def test_from_nothing_to_a_sorted_statement(page: Page, site: str) -> None:
    first_account(page, site)
    page.locator("input[type=file]").set_input_files(SAMPLES / "savings-debit-credit.csv")
    expect(page.get_by_text("Every balance adds up")).to_be_visible()
    expect(page.get_by_text("1 row could not be read")).to_be_visible()
    import_sample(page, "savings-debit-credit.csv", 9)

    page.get_by_role("link", name="Transactions").click()
    page.get_by_label("Category for Chai Point, 6 Jun 2026").first.select_option("Eating out")
    page.get_by_role("button", name="Always use it for Chai Point").click()
    expect(page.get_by_text("Rule saved.")).to_be_visible()
    page.get_by_label("Category", exact=True).select_option("No category")
    # Only the card bill is left, because the card itself has not been imported.
    expect(page.locator(".payee-name")).to_have_text(["Card payment"])


def test_overlap_is_skipped_and_an_import_can_be_undone(page: Page, site: str) -> None:
    first_account(page, site)
    import_sample(page, "savings-debit-credit.csv", 9)
    page.locator("input[type=file]").set_input_files(SAMPLES / "savings-overlap.csv")
    expect(page.get_by_text("2 rows are already here")).to_be_visible()
    import_sample(page, "savings-overlap.csv", 2)

    newest = page.locator(".history li").first
    newest.get_by_role("button", name="Undo").click()
    newest.get_by_role("button", name="Remove").click()
    expect(page.locator(".history li")).to_have_count(1)
    page.get_by_role("link", name="Transactions").click()
    expect(page.get_by_text("9 transactions.")).to_be_visible()


def test_a_bad_file_explains_itself(page: Page, site: str, tmp_path: Path) -> None:
    first_account(page, site)
    messy = page.locator("input[type=file]")
    messy.set_input_files(SAMPLES / "messy.csv")
    expect(page.get_by_text("The balance does not add up at lines 6, 7")).to_be_visible()
    expect(page.get_by_text("Line 4: date does not match the rest")).to_be_visible()


def test_split_shows_up_under_both_categories(page: Page, demo_site: str) -> None:
    page.goto(f"{demo_site}/transactions?q=bescom")
    page.get_by_role("button", name="Bescom Electricity").last.click()
    page.get_by_role("button", name="Split", exact=True).click()
    page.get_by_label("Amount of part 1").fill("100.50")
    page.get_by_label("Category of part 2").select_option("Gifts")
    page.get_by_role("button", name="Save split").click()
    expect(page.get_by_text("Utilities, Gifts")).to_be_visible()
    page.goto(f"{demo_site}/transactions")
    page.get_by_label("Category", exact=True).select_option("Gifts")
    expect(page.get_by_text("1 transaction.")).to_be_visible()


def test_budget_goal_and_holding(page: Page, site: str) -> None:
    page.goto(f"{site}/budgets")
    page.get_by_role("button", name="Add a budget").click()
    page.get_by_label("Category").select_option("Groceries")
    page.get_by_label("Limit each month").fill("5,000")
    page.get_by_role("button", name="Save budget").click()
    expect(page.get_by_text("₹0 of ₹5,000. ₹5,000 left.")).to_be_visible()

    page.goto(f"{site}/goals")
    page.get_by_role("button", name="Add a goal").click()
    page.get_by_label("What for").fill("Laptop")
    page.get_by_label("Target in ₹").fill("60000")
    page.get_by_label("Needed by").fill(f"{date.today().year + 1}-{date.today():%m}-15")
    page.get_by_role("button", name="Save goal").click()
    expect(page.get_by_text("Save ₹5,000 a month for 12 months")).to_be_visible()
    page.get_by_label("Amount for Laptop").fill("6000")
    page.get_by_role("button", name="Put in").click()
    expect(page.get_by_text("₹6,000 of ₹60,000 saved.")).to_be_visible()

    page.goto(f"{site}/net-worth")
    page.get_by_label("Name").fill("Provident fund")
    page.get_by_role("button", name="Add", exact=True).click()
    page.get_by_role("button", name="Update Provident fund").click()
    page.get_by_label("Value of Provident fund").fill("250000")
    page.get_by_role("button", name="Save value").click()
    expect(page.locator(".hero")).to_have_text("₹2,50,000")


def test_a_rule_can_be_tried_first(page: Page, demo_site: str) -> None:
    page.goto(f"{demo_site}/rules")
    page.get_by_role("button", name="Add a rule").click()
    page.get_by_label("Text to look for").fill("CHAI POINT")
    page.get_by_role("button", name="Try it").click()
    expect(page.locator(".trial")).to_contain_text("Matches")
    page.get_by_role("button", name="Cancel").click()


def test_month_and_charts_work_from_the_keyboard(page: Page, demo_site: str) -> None:
    page.goto(demo_site)
    chart = page.get_by_role("img", name="Running total")
    chart.focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".tip")).to_contain_text("Day 2")
    page.get_by_role("button", name="Previous month").click()
    heading = page.locator(".headline h2")
    before = heading.text_content()
    page.reload()
    # The chosen month is still there after a reload.
    expect(heading).to_have_text(before or "")
