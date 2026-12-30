import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SharedProvider } from "../lib/api";
import { MonthProvider } from "../lib/month";
import type { Overview } from "../lib/types";
import { OverviewPage } from "./Overview";

const month = (name: string, spending: number) => ({
  month: name,
  income_paise: 0,
  spending_paise: spending,
  net_paise: -spending,
});
/** 100 a day, up to one day of the month. */
const line = (days: number, until: number) =>
  Array.from({ length: days }, (_, index) => (index < until ? (index + 1) * 10000 : null));

let overview: Overview;
let asked: string[] = [];

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.startsWith("/api/overview")) {
      asked.push(url);
      return Response.json(overview);
    }
    if (url.startsWith("/api/accounts")) return Response.json([{ transactions: 1 }]);
    return Response.json([]);
  });
  asked = [];
  overview = {
    month: "2026-12",
    total: month("2026-12", 200000),
    previous: month("2026-11", 300000),
    transactions: 5,
    needs_category: 0,
    categories: [],
    merchants: [],
    running: line(31, 20),
    running_previous: line(30, 30),
    behind: [],
  };
});
afterEach(cleanup);

const show = () =>
  render(
    <MemoryRouter>
      <SharedProvider>
        <MonthProvider>
          <OverviewPage />
        </MonthProvider>
      </SharedProvider>
    </MemoryRouter>,
  );

it("compares part of a month with the same part of the last one", async () => {
  overview.running_previous = overview.running_previous.map((paise) => (paise ?? 0) * 2);
  show();
  await screen.findByText("By 20 December, ₹2,000 less than in November");
});

it("compares only as far as every account is on record", async () => {
  overview.behind = [
    { account: "Savings", known_until: "2026-12-20" },
    { account: "Card", known_until: "2026-12-05" },
  ];
  overview.running_previous = overview.running_previous.map((paise) => (paise ?? 0) * 3);
  show();
  await screen.findByText("By 5 December, ₹1,000 less than in November");
  cleanup();
  overview.behind = [{ account: "Card", known_until: "2026-11-30" }];
  show();
  await screen.findByText("Not enough on record to compare with November");
});

it("compares a whole month with a whole month", async () => {
  overview.running = line(31, 31);
  overview.total.spending_paise = 310000;
  show();
  await screen.findByText("₹100 more than November");
});

it("does not call it overspending when no income is on record", async () => {
  show();
  const income = await screen.findByText("Income", { selector: "dt" });
  expect(income.nextSibling?.textContent).toBe("₹0");
  expect(screen.queryByText("Overspent")).toBeNull();
  cleanup();
  overview.total = { ...overview.total, income_paise: 150000, net_paise: -50000 };
  show();
  expect((await screen.findByText("Overspent")).nextSibling?.textContent).toBe("₹500");
});

it("does not compare with a month that was only partly recorded", async () => {
  overview.running_previous = line(30, 30).map((paise, index) => (index < 18 ? null : paise));
  show();
  await screen.findByText("Nothing to compare with, as November is only partly recorded");
});

it("does not take a missing statement for a month without spending", async () => {
  overview = { ...overview, transactions: 0, running: line(31, 0), total: month("2026-12", 0) };
  overview.behind = [
    { account: "Savings", known_until: "2026-11-30" },
    { account: "Card", known_until: "2026-10-18" },
  ];
  show();
  await screen.findByText("Nothing recorded in December 2026");
  expect(screen.getByText("Savings is recorded up to 30 Nov 2026")).toBeTruthy();
  expect(screen.queryByText("₹0")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show November 2026" }));
  await waitFor(() => expect(asked.at(-1)).toContain("month=2026-11"));
});
