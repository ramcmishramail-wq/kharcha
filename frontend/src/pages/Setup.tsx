import { type FormEvent, useState } from "react";
import { StatementCheck } from "../components/StatementCheck";
import { ConfirmButton, Page, Problem } from "../components/ui";
import { useData, useNotice, useSave } from "../lib/api";
import { dayName, parseRupees, plural, rupees } from "../lib/format";
import type { Account, Category, CategoryKind } from "../lib/types";

const KINDS = { bank: "Bank account", card: "Credit card", cash: "Cash" } as const;
const CATEGORY_KINDS: Record<CategoryKind, string> = {
  expense: "Spending",
  income: "Income",
  transfer: "Moving money (counts as neither)",
};

export function SetupPage() {
  const accounts = useData<Account[]>("/accounts");
  const categories = useData<Category[]>("/categories");
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const save = useSave();

  return (
    <Page
      title="Accounts"
      actions={
        <button type="button" onClick={() => setEditing("new")}>
          Add an account
        </button>
      }
    >
      <Problem message={accounts.error ?? categories.error} />
      {editing === "new" && (
        <div className="panel">
          <AccountForm onDone={() => setEditing(null)} />
        </div>
      )}
      {accounts.data?.length === 0 && editing === null && (
        <p className="hint">Add the bank account or card your statements come from.</p>
      )}
      <ul className="lines accounts">
        {accounts.data?.map((account) =>
          editing === account.id ? (
            <li key={account.id}>
              <AccountForm account={account} onDone={() => setEditing(null)} />
            </li>
          ) : (
            <li key={account.id}>
              <div>
                <strong>{account.name}</strong>
                <small>
                  {KINDS[account.kind]}, {plural(account.transactions, "transaction")}
                  {account.last_date && `, up to ${dayName(account.last_date)}`}
                </small>
                <StatementCheck account={account} />
              </div>
              <span className="balance">{rupees(account.balance_paise)}</span>
              <span className="actions">
                <button type="button" className="quiet" onClick={() => setEditing(account.id)}>
                  Change
                </button>
                <ConfirmButton
                  label="Delete"
                  question={
                    account.transactions
                      ? `Delete it with ${plural(account.transactions, "transaction")}?`
                      : "Delete this account?"
                  }
                  confirm="Delete"
                  onConfirm={() => save("DELETE", `/accounts/${account.id}`)}
                />
              </span>
            </li>
          ),
        )}
      </ul>

      <section>
        <h2>Categories</h2>
        <CategoryForm />
        <div className="category-groups">
          {(Object.keys(CATEGORY_KINDS) as CategoryKind[]).map((kind) => (
            <div key={kind}>
              <h3>{CATEGORY_KINDS[kind]}</h3>
              <ul className="lines">
                {categories.data
                  ?.filter((category) => category.kind === kind)
                  .map((category) => (
                    <CategoryLine key={category.id} category={category} />
                  ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </Page>
  );
}

export function AccountForm({ account, onDone }: { account?: Account; onDone: () => void }) {
  const save = useSave();
  const say = useNotice();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const opening = parseRupees(String(form.get("opening")) || "0");
    if (opening === null) {
      say("Enter the opening balance as a number, such as 12500.50.");
      return;
    }
    const saved = await save(
      account ? "PUT" : "POST",
      account ? `/accounts/${account.id}` : "/accounts",
      { name: form.get("name"), kind: form.get("kind"), opening_paise: opening },
    );
    if (saved) onDone();
  };
  return (
    <form className="fields" onSubmit={submit}>
      <label>
        Name
        <input name="name" required maxLength={60} autoFocus defaultValue={account?.name} />
      </label>
      <label>
        Type
        <select name="kind" defaultValue={account?.kind ?? "bank"}>
          {Object.entries(KINDS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Balance before the first statement, in ₹
        <input
          name="opening"
          inputMode="decimal"
          placeholder="0"
          defaultValue={account ? account.opening_paise / 100 : ""}
        />
      </label>
      <div className="actions">
        <button type="submit">Save account</button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function CategoryForm() {
  const save = useSave();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const body = { name: form.get("name"), kind: form.get("kind") };
    if (await save("POST", "/categories", body)) element.reset();
  };
  return (
    <form className="inline" onSubmit={submit}>
      <input name="name" aria-label="New category" placeholder="New category" required maxLength={60} />
      <select name="kind" aria-label="What it counts as">
        <option value="expense">Spending</option>
        <option value="income">Income</option>
        <option value="transfer">Moving money</option>
      </select>
      <button type="submit" className="quiet">
        Add category
      </button>
    </form>
  );
}

function CategoryLine({ category }: { category: Category }) {
  const [name, setName] = useState<string | null>(null);
  const save = useSave();
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const body = { name, kind: category.kind };
    if (await save("PUT", `/categories/${category.id}`, body)) setName(null);
  };
  if (name !== null) {
    return (
      <li>
        <form className="inline" onSubmit={submit}>
          <input
            aria-label={`New name for ${category.name}`}
            required
            autoFocus
            maxLength={60}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button type="submit" className="quiet">
            Save
          </button>
          <button type="button" className="quiet" onClick={() => setName(null)}>
            Cancel
          </button>
        </form>
      </li>
    );
  }
  return (
    <li>
      <span>{category.name}</span>
      <span className="actions">
        <button
          type="button"
          className="quiet"
          aria-label={`Rename ${category.name}`}
          onClick={() => setName(category.name)}
        >
          Rename
        </button>
        <ConfirmButton
          label="Delete"
          question="Its rules and budgets go too."
          confirm="Delete"
          onConfirm={() => save("DELETE", `/categories/${category.id}`)}
        />
      </span>
    </li>
  );
}
