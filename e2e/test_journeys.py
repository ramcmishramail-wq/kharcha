"""The things a person comes to do, done the way they would do them."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from playwright.sync_api import Page, expect

from kharcha.months import add_months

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


def test_an_older_statement_is_one_click_away(page: Page, site: str) -> None:
    first_account(page, site)
    import_sample(page, "savings-debit-credit.csv", 9)
    page.get_by_role("link", name="Overview").click()
    expect(page.get_by_role("heading", name="Nothing recorded in")).to_be_visible()
    expect(page.get_by_text("Savings is recorded up to 30 Jun 2026")).to_be_visible()
    page.get_by_role("button", name="Show June 2026").click()
    expect(page.locator(".hero")).to_have_text("₹27,829")


def test_overlap_is_skipped_and_an_import_can_be_undone(page: Page, site: str) -> None:
    first_account(page, site)
    import_sample(page, "savings-debit-credit.csv", 9)
    page.locator("input[type=file]").set_input_files(SAMPLES / "savings-overlap.csv")
    expect(page.get_by_text("2 rows are already here")).to_be_visible()
    import_sample(page, "savings-overlap.csv", 2)

    newest = page.locator(".history li").first
    # The list refreshes just after the notice appears. Until then the older import is on top.
    expect(newest).to_contain_text("savings-overlap.csv")
    newest.get_by_role("button", name="Undo").click()
    newest.get_by_role("button", name="Remove").click()
    expect(page.locator(".history li")).to_have_count(1)
    page.get_by_role("link", name="Transactions").click()
    expect(page.get_by_text("9 transactions.")).to_be_visible()


def test_a_bad_file_explains_itself(page: Page, site: str, tmp_path: Path) -> None:
    first_account(page, site)
    messy = page.locator("input[type=file]")
    messy.set_input_files(SAMPLES / "messy.csv")
    expect(page.get_by_text("The balance does not add up at line 6; line 7")).to_be_visible()
    expect(page.get_by_text("line 4: date does not match the rest")).to_be_visible()


def test_a_missing_statement_is_noticed(page: Page, site: str) -> None:
    first_account(page, site)
    import_sample(page, "savings-debit-credit.csv", 9)
    page.get_by_role("button", name="Start from ₹23,840.50").click()
    expect(page.get_by_text("Matches the bank’s balance on 30 Jun 2026.")).to_be_visible()

    import_sample(page, "savings-after-a-gap.csv", 3)
    gap = page.get_by_text("₹48,260.00 came in between 30 Jun 2026 and 1 Aug 2026")
    expect(gap).to_be_visible()
    page.get_by_role("link", name="Accounts").click()
    expect(gap).to_be_visible()


def test_a_corrected_date_order_is_remembered(page: Page, site: str) -> None:
    def choose(rows: str) -> None:
        text = f"Date,Narration,Amount\n{rows}"
        page.locator("input[type=file]").set_input_files(
            {"name": "export.csv", "mimeType": "text/csv", "buffer": text.encode()}
        )

    first_account(page, site)
    choose("04/02/2026,CHAI POINT,-60\n04/03/2026,BLINKIT,-642\n")
    expect(page.get_by_text("These dates fit two readings.")).to_be_visible()
    expect(page.locator(".preview-rows .date")).to_have_text(["4 Feb 2026", "4 Mar 2026"])
    page.get_by_role("button", name="Read the month first").click()
    expect(page.locator(".preview-rows .date")).to_have_text(["2 Apr 2026", "3 Apr 2026"])
    page.get_by_role("button", name="Import 2 transactions").click()
    expect(page.get_by_text("2 transactions imported.")).to_be_visible()

    choose("05/06/2026,CHAI POINT,-60\n")
    expect(page.get_by_text("The dates are read with the month first.")).to_be_visible()
    expect(page.locator(".preview-rows .date")).to_have_text(["6 May 2026"])


def test_a_locked_pdf_asks_for_its_password(page: Page, site: str) -> None:
    first_account(page, site)
    page.locator("input[type=file]").set_input_files(SAMPLES / "savings-locked.pdf")
    expect(page.get_by_text("This PDF is locked")).to_be_visible()
    box = page.get_by_label("Password for this file")
    box.fill("wrong")
    page.get_by_role("button", name="Open file").click()
    expect(page.get_by_text("That password does not open this PDF")).to_be_visible()
    box.fill("sample1234")
    page.get_by_role("button", name="Open file").click()
    page.get_by_role("button", name="Import 9 transactions").click()
    expect(page.get_by_text("9 transactions imported.")).to_be_visible()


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
    page.get_by_label("Needed by").fill(add_months(date.today(), 11).isoformat())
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
