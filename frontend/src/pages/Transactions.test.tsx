import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SharedProvider } from "../lib/api";
import { TransactionsPage } from "./Transactions";

const plain = {
  id: 7,
  account_id: 1,
  account: "Bank",
  date: "2026-06-06",
  description: "UPI-CHAI POINT",
  merchant: "Chai Point",
  amount_paise: -6000,
  category_id: null,
  category: null,
  category_source: "none",
  confidence: null,
  matched: false,
  note: "",
  splits: [],
};
const calls: { method: string; url: string; body: unknown }[] = [];
let item = plain;
let failing = false;

beforeEach(() => {
  calls.length = 0;
  item = plain;
  failing = false;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({ method, url, body: init.body ? JSON.parse(String(init.body)) : null });
    if (method !== "GET" && failing) {
      return Response.json({ detail: "That category no longer exists." }, { status: 404 });
    }
    if (method === "PATCH") return Response.json({ transaction: item, recategorised: 3 });
    if (url.startsWith("/api/categories")) {
      return Response.json([{ id: 3, name: "Eating out", kind: "expense" }]);
    }
    if (url.startsWith("/api/accounts")) return Response.json([]);
    return Response.json({ items: [item], total: 1, money_in_paise: 0, money_out_paise: 6000 });
  });
});
afterEach(cleanup);

const show = (path = "/transactions") =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <SharedProvider>
        <TransactionsPage />
      </SharedProvider>
    </MemoryRouter>,
  );

const choose = async () => {
  await screen.findAllByRole("option", { name: "Eating out" });
  const select = await screen.findByLabelText(/^Category for Chai Point/);
  fireEvent.change(select, { target: { value: "3" } });
};

it("offers to remember a category after it is chosen", async () => {
  show();
  await choose();
  fireEvent.click(await screen.findByText("Always use it for Chai Point"));
  await screen.findByText("Rule saved. 3 other transactions updated.");
  const patches = calls.filter((call) => call.method === "PATCH");
  expect(patches.map((call) => call.body)).toEqual([
    { category_id: 3 },
    { category_id: 3, remember: true },
  ]);
});

it("shows the server's reason when a change fails", async () => {
  failing = true;
  show();
  await choose();
  await screen.findByText("That category no longer exists.");
});

it("takes its filters from the address", async () => {
  show("/transactions?category=none&month=2026-06&page=1");
  await screen.findByText(/1 transaction in June 2026/);
  const list = calls.find((call) => call.url.startsWith("/api/transactions?"));
  expect(list?.url).toContain("category=none&month=2026-06&limit=50&offset=50");
});

it("shows one year of a category until a month is chosen", async () => {
  show("/transactions?category=3&start=2026-04-01&end=2027-03-31");
  await screen.findByText(/1 transaction from 1 Apr 2026 to 31 Mar 2027/);
  const asked = () => calls.findLast((call) => call.url.startsWith("/api/transactions?"))?.url;
  expect(asked()).toContain("category=3&start=2026-04-01&end=2027-03-31");
  fireEvent.change(screen.getByLabelText("Month"), { target: { value: "2026-06" } });
  await screen.findByText(/1 transaction in June 2026/);
  expect(asked()).toContain("category=3&month=2026-06&limit");
});

it("tells half a transfer from a whole one", async () => {
  for (const [matched, label] of [
    [false, "To be matched"],
    [true, "Matched"],
  ] as const) {
    item = { ...plain, category_source: "transfer", matched };
    show();
    expect(await screen.findByText(label)).toBeTruthy();
    cleanup();
  }
});

it("searches once typing pauses", async () => {
  show();
  const box = await screen.findByRole("searchbox");
  for (const value of ["c", "ch", "chai"]) fireEvent.change(box, { target: { value } });
  await waitFor(() => expect(calls.some((call) => call.url.includes("q=chai"))).toBe(true));
  expect(calls.some((call) => /q=ch?&/.test(call.url))).toBe(false);
});

it("gives the last part of a split whatever is left", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Chai Point" }));
  fireEvent.click(screen.getByRole("button", { name: "Split" }));
  fireEvent.change(screen.getByLabelText("Category of part 1"), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("Category of part 2"), { target: { value: "3" } });
  const amount = screen.getByLabelText("Amount of part 1");

  fireEvent.change(amount, { target: { value: "60" } });
  fireEvent.click(screen.getByText("Save split"));
  await screen.findByText(/come to less than ₹60.00/);
  expect(calls.some((call) => call.method === "PUT")).toBe(false);

  fireEvent.change(amount, { target: { value: "19.99" } });
  expect(screen.getByLabelText("Amount left for the last part").textContent).toBe("₹40.01");
  fireEvent.click(screen.getByText("Save split"));
  await waitFor(() =>
    expect(calls.find((call) => call.method === "PUT")?.body).toEqual({
      parts: [
        { category_id: 3, amount_paise: -1999 },
        { category_id: 3, amount_paise: -4001 },
      ],
    }),
  );
});
