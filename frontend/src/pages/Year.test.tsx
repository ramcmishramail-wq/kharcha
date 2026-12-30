import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SharedProvider } from "../lib/api";
import { YearPage } from "./Year";

const months = ["04", "05", "06", "07", "08", "09", "10", "11", "12"].map((m) => `2026-${m}`);
const year = [...months, "2027-01", "2027-02", "2027-03"];
let amounts: number[];

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-30T12:00:00"), toFake: ["Date"] });
  amounts = year.map(() => 10000);
  vi.stubGlobal("fetch", async () =>
    Response.json({
      months: year,
      income: [],
      spending: [
        { category_id: 3, name: "Groceries", months: amounts, total_paise: 90000, previous_paise: 0 },
      ],
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const show = async () => {
  render(
    <MemoryRouter>
      <SharedProvider>
        <YearPage />
      </SharedProvider>
    </MemoryRouter>,
  );
  return screen.findByRole("link", { name: "Groceries" });
};
const row = (link: HTMLElement) =>
  within(link.closest("tr") as HTMLElement)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);

it("links a category to the transactions of that year", async () => {
  const link = await show();
  expect(link.getAttribute("href")).toBe(
    "/transactions?category=3&start=2026-04-01&end=2027-03-31",
  );
});

it("leaves out the months to come, unless they hold something", async () => {
  amounts = year.map((month) => (month > "2026-12" ? 0 : 10000));
  expect(row(await show())).toHaveLength(2 + 9);
  cleanup();
  // Written down for March already. January and February keep their places before it.
  amounts[11] = 77700;
  expect(row(await show()).slice(-4)).toEqual(["₹100", "–", "–", "₹777"]);
});
