import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SharedProvider } from "../lib/api";
import type { Account, ImportPreview } from "../lib/types";
import { ImportPage } from "./Import";

const account: Account = {
  id: 1,
  name: "Bank",
  kind: "bank",
  opening_paise: 0,
  balance_paise: -30000,
  transactions: 2,
  last_date: "2026-06-03",
  check: {
    as_of: "2026-06-03",
    stated_paise: 55000,
    ledger_paise: -30000,
    opening_paise: 100000,
    gaps: [
      { kind: "missing", after: "2026-04-01", before: "2026-06-03", amount_paise: -15000 },
      { kind: "extra", after: "2026-06-03", before: "2026-06-03", amount_paise: -4000 },
    ],
  },
};
const preview: ImportPreview = {
  columns: {},
  date_format: "%d/%m/%Y",
  date_order: "day",
  either_order: true,
  date_is_guess: true,
  swapped: false,
  new: 1,
  duplicates: 0,
  balances_checked: 0,
  balance_breaks: [],
  unreadable: [],
  rows: [
    {
      place: "line 2",
      date: "2026-04-03",
      description: "SHOP",
      merchant: "Shop",
      amount_paise: 10000,
      category_id: null,
      category_source: "none",
      duplicate: false,
    },
  ],
};
let accounts: Account[] = [];
let calls: { method: string; url: string; body: unknown }[] = [];

beforeEach(() => {
  accounts = [account];
  calls = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const { body } = init;
    if (body instanceof FormData) {
      const { file: _, ...fields } = Object.fromEntries(body);
      calls.push({ method, url, body: fields });
      const order = (fields.order as "day" | "month") ?? "day";
      const swapped = fields.swap === "true";
      return Response.json({ ...preview, date_order: order, date_is_guess: !fields.order, swapped });
    }
    if (method !== "GET") {
      calls.push({ method, url, body: JSON.parse(String(body)) });
      return Response.json(account);
    }
    return Response.json(url === "/api/accounts" ? accounts : []);
  });
});
afterEach(cleanup);

const show = async () => {
  render(
    <MemoryRouter>
      <SharedProvider>
        <ImportPage />
      </SharedProvider>
    </MemoryRouter>,
  );
  await screen.findByRole("option", { name: "Bank" });
};
const sent = () => calls.filter((call) => call.url === "/api/imports/preview").map((c) => c.body);

it("sends nothing about dates and direction until the person corrects them", async () => {
  await show();
  const file = new File(["x"], "a.csv");
  fireEvent.change(screen.getByLabelText(/Choose a statement/), { target: { files: [file] } });

  fireEvent.click(await screen.findByRole("button", { name: "Read the month first" }));
  // Once chosen it is no longer a guess, and it can be put back.
  await screen.findByRole("button", { name: "Read the day first" });
  expect(screen.getByText(/The dates are read with the month first/)).toBeTruthy();

  fireEvent.click(screen.getByLabelText(/the wrong way round/));
  await waitFor(() => expect(sent()).toHaveLength(3));
  expect(sent()).toEqual([
    { account_id: "1" },
    { account_id: "1", order: "month" },
    { account_id: "1", order: "month", swap: "true" },
  ]);
  await waitFor(() =>
    expect(screen.getByLabelText<HTMLInputElement>(/the wrong way round/).checked).toBe(true),
  );
});

it("explains why an account does not match its bank, and fixes the opening balance", async () => {
  await show();
  const reasons = (await screen.findAllByRole("listitem")).map((item) => item.textContent);
  expect(reasons).toEqual([
    expect.stringContaining("the bank’s balance was ₹550.00. Here it is -₹300.00."),
    expect.stringContaining("starts from ₹1,000.00, and this account from ₹0.00."),
    expect.stringContaining("₹150.00 went out between 1 Apr 2026 and 3 Jun 2026"),
    expect.stringContaining("₹40.00 recorded on 3 Jun 2026 is not in the bank’s balance"),
  ]);
  fireEvent.click(screen.getByRole("button", { name: "Start from ₹1,000.00" }));
  await waitFor(() =>
    expect(calls).toEqual([
      {
        method: "PUT",
        url: "/api/accounts/1",
        body: { name: "Bank", kind: "bank", opening_paise: 100000 },
      },
    ]),
  );
});

it("says so when everything matches", async () => {
  accounts = [{ ...account, opening_paise: 100000, check: { ...account.check!, gaps: [] } }];
  await show();
  expect(await screen.findByText("Matches the bank’s balance on 3 Jun 2026.")).toBeTruthy();
});
