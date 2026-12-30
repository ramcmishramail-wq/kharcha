import { type FormEvent, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Amount, CategoryOptions, ConfirmButton, Empty, Page, Problem } from "../components/ui";
import { useData, useNotice, useSave } from "../lib/api";
import { dayName, monthName, parseRupees, plural, rupees, todayIso } from "../lib/format";
import type { Account, Category, Transaction, TransactionPage } from "../lib/types";

const PAGE_SIZE = 50;
const FILTERS = ["q", "account_id", "category", "source", "month", "start", "end", "sort"] as const;

function sourceLabel({ category_source: source, matched }: Transaction): string | null {
  if (source === "learned") return "Guess";
  if (source === "transfer") return matched ? "Matched" : "To be matched";
  return null;
}

export function TransactionsPage() {
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [text, setText] = useState(params.get("q") ?? "");
  const save = useSave();
  const say = useNotice();

  const pageNumber = Math.max(0, Number(params.get("page") ?? 0) || 0);
  const query = new URLSearchParams();
  for (const name of FILTERS) {
    const value = params.get(name);
    if (value) query.set(name, value);
  }
  const exportQuery = new URLSearchParams(query);
  exportQuery.delete("sort");
  query.set("limit", String(PAGE_SIZE));
  query.set("offset", String(pageNumber * PAGE_SIZE));

  const { data, error } = useData<TransactionPage>(`/transactions?${query}`);
  const categories = useData<Category[]>("/categories").data ?? [];
  const accounts = useData<Account[]>("/accounts").data ?? [];

  const filter = (name: string, value: string) => {
    setSelected(new Set());
    setParams(
      (old) => {
        const next = new URLSearchParams(old);
        if (value) next.set(name, value);
        else next.delete(name);
        if (name !== "page") next.delete("page");
        // A month takes the place of the stretch of time that another page linked to.
        if (name === "month") for (const edge of ["start", "end"]) next.delete(edge);
        return next;
      },
      { replace: name === "q" },
    );
  };

  // Search as you type, but only once the typing pauses.
  const applied = params.get("q") ?? "";
  useEffect(() => {
    if (text === applied) return;
    const timer = setTimeout(() => filter("q", text), 250);
    return () => clearTimeout(timer);
  });

  const categorise = async (item: Transaction, value: string) => {
    const category = categories.find((c) => String(c.id) === value);
    const saved = await save("PATCH", `/transactions/${item.id}`, {
      category_id: category?.id ?? null,
    });
    if (!saved || !category) return;
    say(`${item.merchant} is now ${category.name}.`, {
      label: `Always use it for ${item.merchant}`,
      run: async () => {
        const rule = await save<{ recategorised: number }>("PATCH", `/transactions/${item.id}`, {
          category_id: category.id,
          remember: true,
        });
        if (!rule) return;
        const others = rule.result.recategorised;
        say(`Rule saved.${others ? ` ${plural(others, "other transaction")} updated.` : ""}`);
      },
    });
  };

  const categoriseSelected = async (value: string) => {
    if (!value) return;
    const saved = await save<{ updated: number }>("POST", "/transactions/categorise", {
      ids: [...selected],
      category_id: value === "none" ? null : Number(value),
    });
    if (saved) {
      say(`${plural(saved.result.updated, "transaction")} updated.`);
      setSelected(new Set());
    }
  };

  const items = data?.items ?? [];
  const filtered = FILTERS.some((name) => name !== "sort" && params.get(name));
  const months = params.get("month");
  const [start, end] = [params.get("start"), params.get("end")];
  const pages = Math.ceil((data?.total ?? 0) / PAGE_SIZE);

  return (
    <Page
      title="Transactions"
      actions={
        <div className="actions">
          <a className="button quiet" href={`/api/transactions/export?${exportQuery}`} download>
            Download CSV
          </a>
          <button type="button" onClick={() => setAdding(!adding)} aria-expanded={adding}>
            Add one by hand
          </button>
        </div>
      }
    >
      {adding && (
        <AddForm accounts={accounts} categories={categories} onDone={() => setAdding(false)} />
      )}

      <div className="filters" role="search">
        <input
          type="search"
          aria-label="Search"
          placeholder="Search narration, payee or note"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <input
          type="month"
          aria-label="Month"
          value={months ?? ""}
          onChange={(e) => filter("month", e.target.value)}
        />
        <select
          aria-label="Category"
          value={params.get("category") ?? ""}
          onChange={(e) => filter("category", e.target.value)}
        >
          <option value="">All categories</option>
          <option value="none">No category</option>
          <CategoryOptions categories={categories} />
        </select>
        <select
          aria-label="Account"
          value={params.get("account_id") ?? ""}
          onChange={(e) => filter("account_id", e.target.value)}
        >
          <option value="">All accounts</option>
          {accounts.map((account) => (
            <option key={account.id} value={account.id}>
              {account.name}
            </option>
          ))}
        </select>
        <select
          aria-label="How it was categorised"
          value={params.get("source") ?? ""}
          onChange={(e) => filter("source", e.target.value)}
        >
          <option value="">Categorised any way</option>
          <option value="learned">Guesses to check</option>
          <option value="manual">Set by hand</option>
          <option value="rule">Set by a rule</option>
          <option value="transfer">Recognised transfers</option>
        </select>
        <select
          aria-label="Order"
          value={params.get("sort") ?? ""}
          onChange={(e) => filter("sort", e.target.value)}
        >
          <option value="">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="largest">Largest first</option>
        </select>
        {filtered && (
          <button
            type="button"
            className="link"
            onClick={() => {
              setText("");
              setSelected(new Set());
              setParams({});
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      <Problem message={error} />

      {data && (
        <div className="table-head">
          {selected.size > 0 ? (
            <label className="bulk">
              {selected.size} selected
              <select value="" onChange={(e) => categoriseSelected(e.target.value)}>
                <option value="">Move to…</option>
                <option value="none">No category</option>
                <CategoryOptions categories={categories} />
              </select>
            </label>
          ) : (
            <p>
              {plural(data.total, "transaction")}
              {months && ` in ${monthName(months)}`}
              {start && ` from ${dayName(start)}`}
              {end && ` to ${dayName(end)}`}. {rupees(data.money_out_paise)} out,{" "}
              {rupees(data.money_in_paise)} in.
            </p>
          )}
        </div>
      )}

      {data && items.length === 0 ? (
        <Empty title={filtered ? "Nothing matches these filters" : "No transactions yet"} />
      ) : (
        <div className="scroll">
          <table className="ledger">
            <thead>
              <tr>
                <th className="check">
                  <input
                    type="checkbox"
                    aria-label="Select all on this page"
                    checked={items.length > 0 && items.every((item) => selected.has(item.id))}
                    onChange={(e) =>
                      setSelected(new Set(e.target.checked ? items.map((item) => item.id) : []))
                    }
                  />
                </th>
                <th>Date</th>
                <th>Payee</th>
                <th>Category</th>
                <th className="number">Amount</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td className="check">
                    <input
                      type="checkbox"
                      aria-label={`Select ${item.merchant}, ${dayName(item.date)}`}
                      checked={selected.has(item.id)}
                      onChange={() => {
                        const next = new Set(selected);
                        if (!next.delete(item.id)) next.add(item.id);
                        setSelected(next);
                      }}
                    />
                  </td>
                  <td className="date">{dayName(item.date)}</td>
                  <td className="payee">
                    <button
                      type="button"
                      className="payee-name"
                      aria-expanded={open === item.id}
                      onClick={() => setOpen(open === item.id ? null : item.id)}
                    >
                      {item.merchant}
                    </button>
                    {open === item.id ? (
                      <Details item={item} categories={categories} />
                    ) : (
                      <small title={item.description}>{item.note || item.description}</small>
                    )}
                  </td>
                  <td className="category">
                    <select
                      aria-label={`Category for ${item.merchant}, ${dayName(item.date)}`}
                      className={
                        item.category_id === null && item.splits.length === 0 ? "unset" : ""
                      }
                      value={item.category_id ?? ""}
                      onChange={(e) => categorise(item, e.target.value)}
                    >
                      <option value="">
                        {item.splits.length ? `Split ${item.splits.length} ways` : "Choose a category"}
                      </option>
                      <CategoryOptions categories={categories} />
                    </select>
                    {item.splits.length > 0 && (
                      <small>
                        {item.splits
                          .map((part) => categories.find((c) => c.id === part.category_id)?.name)
                          .join(", ")}
                      </small>
                    )}
                    {sourceLabel(item) && (
                      <span className={`tag ${item.category_source}`}>{sourceLabel(item)}</span>
                    )}
                  </td>
                  <td className="number">
                    <Amount paise={item.amount_paise} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {pages > 1 && (
        <nav className="pager" aria-label="Pages of transactions">
          <button
            type="button"
            className="quiet"
            disabled={pageNumber === 0}
            onClick={() => filter("page", String(pageNumber - 1))}
          >
            Previous
          </button>
          <span>
            Page {pageNumber + 1} of {pages}
          </span>
          <button
            type="button"
            className="quiet"
            disabled={pageNumber + 1 >= pages}
            onClick={() => filter("page", String(pageNumber + 1))}
          >
            Next
          </button>
        </nav>
      )}
    </Page>
  );
}

function Details({ item, categories }: { item: Transaction; categories: Category[] }) {
  const [splitting, setSplitting] = useState(false);
  const [note, setNote] = useState(item.note);
  const save = useSave();
  const say = useNotice();
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (await save("PATCH", `/transactions/${item.id}`, { note })) say("Note saved.");
  };
  return (
    <div className="details">
      <p>{item.description}</p>
      <p>
        {item.account}
        {item.category_source === "learned" &&
          item.confidence !== null &&
          `. The category is a guess from similar payees, ${Math.round(item.confidence * 100)}% sure.`}
        {item.category_source === "transfer" &&
          (item.matched
            ? ". Matched with the same amount in another of your accounts, so it is not counted as spending."
            : ". This looks like money moving between your own accounts, so it counts as neither spending nor income. It is matched once the other account’s statement is here.")}
      </p>
      <form onSubmit={submit}>
        <input
          aria-label="Note"
          placeholder="Add a note"
          maxLength={500}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <button type="submit" className="quiet" disabled={note === item.note}>
          Save note
        </button>
        <button
          type="button"
          className="quiet"
          aria-expanded={splitting}
          onClick={() => setSplitting(!splitting)}
        >
          {item.splits.length ? "Change split" : "Split"}
        </button>
        <ConfirmButton
          label="Delete"
          question="Delete this transaction?"
          confirm="Delete"
          onConfirm={() => save("DELETE", `/transactions/${item.id}`)}
        />
      </form>
      {splitting && (
        <SplitForm item={item} categories={categories} onDone={() => setSplitting(false)} />
      )}
    </div>
  );
}

/** Divide one bill between categories. The last part always takes whatever is left. */
function SplitForm({
  item,
  categories,
  onDone,
}: {
  item: Transaction;
  categories: Category[];
  onDone: () => void;
}) {
  const save = useSave();
  const say = useNotice();
  const whole = Math.abs(item.amount_paise);
  const [parts, setParts] = useState(() =>
    item.splits.length
      ? item.splits.map((part) => ({
          category: String(part.category_id),
          amount: String(Math.abs(part.amount_paise) / 100),
        }))
      : [
          { category: String(item.category_id ?? ""), amount: "" },
          { category: "", amount: "" },
        ],
  );
  const typed = parts.slice(0, -1).map((part) => parseRupees(part.amount));
  const rest = whole - typed.reduce<number>((sum, paise) => sum + (paise ?? 0), 0);
  const change = (index: number, field: "category" | "amount", value: string) =>
    setParts(parts.map((part, i) => (i === index ? { ...part, [field]: value } : part)));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (typed.some((paise) => !paise || paise < 0) || rest <= 0) {
      say(`Enter amounts above zero that come to less than ${rupees(whole)}.`);
      return;
    }
    const sign = Math.sign(item.amount_paise);
    const body = {
      parts: parts.map((part, index) => ({
        category_id: Number(part.category),
        amount_paise: sign * (typed[index] ?? rest),
      })),
    };
    if (await save("PUT", `/transactions/${item.id}/split`, body)) onDone();
  };

  return (
    <form className="split" onSubmit={submit}>
      {parts.map((part, index) => {
        const isLast = index === parts.length - 1;
        return (
          <div key={index}>
            <select
              aria-label={`Category of part ${index + 1}`}
              required
              value={part.category}
              onChange={(e) => change(index, "category", e.target.value)}
            >
              <option value="">Choose a category</option>
              <CategoryOptions categories={categories} />
            </select>
            {isLast ? (
              <output aria-label="Amount left for the last part">{rupees(rest)}</output>
            ) : (
              <input
                aria-label={`Amount of part ${index + 1}`}
                inputMode="decimal"
                placeholder="₹"
                required
                value={part.amount}
                onChange={(e) => change(index, "amount", e.target.value)}
              />
            )}
            {parts.length > 2 && !isLast && (
              <button
                type="button"
                className="quiet"
                aria-label={`Remove part ${index + 1}`}
                onClick={() => setParts(parts.filter((_, i) => i !== index))}
              >
                ×
              </button>
            )}
          </div>
        );
      })}
      <div className="actions">
        <button type="submit">Save split</button>
        <button
          type="button"
          className="quiet"
          disabled={parts.length >= 20}
          onClick={() => setParts([{ category: "", amount: "" }, ...parts])}
        >
          Add a part
        </button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function AddForm({
  accounts,
  categories,
  onDone,
}: {
  accounts: Account[];
  categories: Category[];
  onDone: () => void;
}) {
  const save = useSave();
  const say = useNotice();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const amount = parseRupees(String(form.get("amount")));
    if (!amount || amount < 0) {
      say("Enter the amount as a number above zero, such as 250 or 99.50.");
      return;
    }
    const category = String(form.get("category"));
    const saved = await save("POST", "/transactions", {
      account_id: Number(form.get("account")),
      date: form.get("date"),
      description: form.get("description"),
      amount_paise: form.get("direction") === "in" ? amount : -amount,
      category_id: category ? Number(category) : null,
    });
    if (saved) {
      say("Transaction added.");
      onDone();
    }
  };
  if (accounts.length === 0) {
    return <p className="nudge">Add an account first, on the Accounts page.</p>;
  }
  return (
    <form className="panel fields" onSubmit={submit}>
      <label>
        Paid to or received from
        <input name="description" required maxLength={500} autoFocus />
      </label>
      <label>
        Amount in ₹
        <input name="amount" inputMode="decimal" required />
      </label>
      <label>
        Direction
        <select name="direction">
          <option value="out">Money out</option>
          <option value="in">Money in</option>
        </select>
      </label>
      <label>
        Date
        <input name="date" type="date" required max={todayIso()} defaultValue={todayIso()} />
      </label>
      <label>
        Account
        <select name="account">
          {accounts.map((account) => (
            <option key={account.id} value={account.id}>
              {account.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Category
        <select name="category">
          <option value="">Choose for me</option>
          <CategoryOptions categories={categories} />
        </select>
      </label>
      <div className="actions">
        <button type="submit">Add transaction</button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}
