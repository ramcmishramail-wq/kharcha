import { type FormEvent, useState } from "react";
import { CategoryOptions, Empty, Page, Problem } from "../components/ui";
import { useData, useNotice, useSave } from "../lib/api";
import { monthName, parseRupees, roundRupees } from "../lib/format";
import { MonthPicker, useMonth } from "../lib/month";
import type { Budget, Category } from "../lib/types";

const STATES = {
  ok: { icon: "✓", label: "On track" },
  at_risk: { icon: "!", label: "Likely to go over" },
  over: { icon: "✕", label: "Over" },
} as const;

export function BudgetsPage() {
  const [month] = useMonth();
  const { data: budgets, error } = useData<Budget[]>(`/budgets?month=${month}`);
  const categories = useData<Category[]>("/categories").data ?? [];
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const free = categories.filter(
    (c) => c.kind === "expense" && !budgets?.some((b) => b.category_id === c.id),
  );
  const limit = budgets?.reduce((sum, b) => sum + b.limit_paise, 0) ?? 0;
  const spent = budgets?.reduce((sum, b) => sum + b.spent_paise, 0) ?? 0;

  return (
    <Page title="Budgets" actions={<MonthPicker />}>
      <Problem message={error} />
      {budgets && budgets.length > 0 && (
        <p className="lede">
          {roundRupees(spent)} spent of {roundRupees(limit)} budgeted for {monthName(month)}.
        </p>
      )}
      {budgets?.length === 0 && editing === null && (
        <Empty title={`No budgets for ${monthName(month)}`}>
          <p>Set a monthly limit for a category and see how the month is going against it.</p>
        </Empty>
      )}
      <ul className="budgets">
        {budgets?.map((budget) =>
          editing === budget.category_id ? (
            <li key={budget.category_id}>
              <BudgetForm budget={budget} free={[]} onDone={() => setEditing(null)} />
            </li>
          ) : (
            <BudgetLine
              key={budget.category_id}
              budget={budget}
              onEdit={() => setEditing(budget.category_id)}
            />
          ),
        )}
      </ul>
      {editing === "new" ? (
        <BudgetForm free={free} onDone={() => setEditing(null)} />
      ) : (
        free.length > 0 && (
          <button type="button" onClick={() => setEditing("new")}>
            Add a budget
          </button>
        )
      )}
    </Page>
  );
}

function BudgetLine({ budget, onEdit }: { budget: Budget; onEdit: () => void }) {
  const { available_paise: available, spent_paise: spent, projected_paise: projected } = budget;
  const share = available > 0 ? Math.max(0, spent / available) : 1;
  const heading = projected !== null && projected > spent && available > 0;
  const state = STATES[budget.state];
  return (
    <li className={`budget ${budget.state}`}>
      <div className="budget-top">
        <h2>{budget.name}</h2>
        <span className="state">
          <span aria-hidden="true">{state.icon}</span> {state.label}
        </span>
        <button
          type="button"
          className="quiet"
          aria-label={`Change the ${budget.name} budget`}
          onClick={onEdit}
        >
          Change
        </button>
      </div>
      <div
        className="meter"
        role="meter"
        aria-label={`${budget.name} budget used`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.min(100, Math.round(share * 100))}
        aria-valuetext={`${roundRupees(spent)} of ${roundRupees(available)}`}
      >
        <span className="meter-fill" style={{ width: `${Math.min(1, share) * 100}%` }} />
        {heading && projected < available && (
          <span className="meter-mark" style={{ left: `${(projected / available) * 100}%` }} />
        )}
      </div>
      <p>
        {roundRupees(spent)} of {roundRupees(available)}.{" "}
        {spent > available
          ? `${roundRupees(spent - available)} over.`
          : `${roundRupees(available - spent)} left.`}
        {heading && ` Likely to end the month near ${roundRupees(projected)}.`}
        {budget.carried_paise !== 0 && (
          <small>
            {" "}
            {roundRupees(budget.limit_paise)} a month,{" "}
            {budget.carried_paise > 0
              ? `plus ${roundRupees(budget.carried_paise)} unspent from before.`
              : `less ${roundRupees(-budget.carried_paise)} overspent before.`}
          </small>
        )}
      </p>
    </li>
  );
}

function BudgetForm({
  budget,
  free,
  onDone,
}: {
  budget?: Budget;
  free: Category[];
  onDone: () => void;
}) {
  const [month] = useMonth();
  const save = useSave();
  const say = useNotice();
  const put = async (categoryId: number, limit: number, rollover: boolean) => {
    const path = `/budgets/${categoryId}/${month}`;
    if (await save("PUT", path, { limit_paise: limit, rollover })) onDone();
  };
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const limit = parseRupees(String(form.get("limit")));
    if (!limit || limit < 0) {
      say("Enter the limit as a number above zero, such as 5000.");
      return;
    }
    put(budget?.category_id ?? Number(form.get("category")), limit, form.has("rollover"));
  };
  return (
    <form className="panel fields" onSubmit={submit}>
      {budget ? (
        <h2>{budget.name}</h2>
      ) : (
        <label>
          Category
          <select name="category">
            <CategoryOptions categories={free} kinds={["expense"]} />
          </select>
        </label>
      )}
      <label>
        Limit each month, in ₹
        <input
          name="limit"
          inputMode="decimal"
          required
          autoFocus
          defaultValue={budget ? budget.limit_paise / 100 : ""}
        />
      </label>
      <label className="tick-box">
        <input name="rollover" type="checkbox" defaultChecked={budget?.rollover} />
        Carry what is left, or overspent, into the next month
      </label>
      <p className="hint">Applies from {monthName(month)} on. Earlier months stay as they were.</p>
      <div className="actions">
        <button type="submit">Save budget</button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
        {budget && (
          <button
            type="button"
            className="quiet"
            onClick={() => put(budget.category_id, 0, false)}
          >
            Stop from {monthName(month)}
          </button>
        )}
      </div>
    </form>
  );
}
