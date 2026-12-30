import { type FormEvent, useState } from "react";
import { ConfirmButton, Empty, Page, Problem } from "../components/ui";
import { useData, useNotice, useSave } from "../lib/api";
import { dayName, parseRupees, plural, roundRupees, todayIso } from "../lib/format";
import type { Goal, Goals } from "../lib/types";

export function GoalsPage() {
  const { data, error } = useData<Goals>("/goals");
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const needed = data?.goals.reduce((sum, goal) => sum + (goal.monthly_paise ?? 0), 0) ?? 0;
  const usual = data?.usual_left_over_paise ?? null;

  return (
    <Page
      title="Goals"
      actions={
        <button type="button" onClick={() => setEditing("new")}>
          Add a goal
        </button>
      }
    >
      <Problem message={error} />
      {needed > 0 && (
        <p className="lede">
          Your dated goals need {roundRupees(needed)} a month.
          {usual !== null &&
            (usual >= needed
              ? ` You usually have ${roundRupees(usual)} left over, so they are within reach.`
              : ` You usually have ${roundRupees(Math.max(0, usual))} left over, which is not enough for all of them.`)}
        </p>
      )}
      {editing === "new" && <GoalForm onDone={() => setEditing(null)} />}
      {data?.goals.length === 0 && editing === null && (
        <Empty title="Nothing to save for yet">
          <p>Name something, set an amount, and see what it takes each month.</p>
        </Empty>
      )}
      <ul className="budgets">
        {data?.goals.map((goal) =>
          editing === goal.id ? (
            <li key={goal.id}>
              <GoalForm goal={goal} onDone={() => setEditing(null)} />
            </li>
          ) : (
            <GoalLine key={goal.id} goal={goal} onEdit={() => setEditing(goal.id)} />
          ),
        )}
      </ul>
    </Page>
  );
}

function outlook(goal: Goal): string {
  const left = roundRupees(goal.target_paise - goal.saved_paise);
  if (goal.state === "reached") return "Reached.";
  if (goal.state === "late" && goal.due) return `${left} short when it fell due on ${dayName(goal.due)}.`;
  if (goal.state === "saving" && goal.due && goal.months_left && goal.monthly_paise) {
    return `${left} to go. Save ${roundRupees(goal.monthly_paise)} a month for ${plural(goal.months_left, "month")} to be ready by ${dayName(goal.due)}.`;
  }
  return `${left} to go.`;
}

function GoalLine({ goal, onEdit }: { goal: Goal; onEdit: () => void }) {
  const [amount, setAmount] = useState("");
  const save = useSave();
  const say = useNotice();
  const share = Math.min(1, goal.saved_paise / goal.target_paise);

  const add = async (sign: 1 | -1) => {
    const paise = parseRupees(amount);
    if (!paise || paise < 0) {
      say("Enter an amount above zero.");
      return;
    }
    const body = { date: todayIso(), amount_paise: sign * paise };
    if (await save("POST", `/goals/${goal.id}/entries`, body)) setAmount("");
  };

  return (
    <li className="budget">
      <div className="budget-top">
        <h2>{goal.name}</h2>
        <span className="state">{Math.floor(share * 100)}%</span>
        <button
          type="button"
          className="quiet"
          aria-label={`Change ${goal.name}`}
          onClick={onEdit}
        >
          Change
        </button>
      </div>
      <div
        className="meter"
        role="meter"
        aria-label={`Saved for ${goal.name}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.floor(share * 100)}
      >
        <span className="meter-fill" style={{ width: `${share * 100}%` }} />
      </div>
      <p>
        {roundRupees(goal.saved_paise)} of {roundRupees(goal.target_paise)} saved. {outlook(goal)}
      </p>
      <form
        className="goal-form"
        onSubmit={(event) => {
          event.preventDefault();
          add(1);
        }}
      >
        <input
          aria-label={`Amount for ${goal.name}, in rupees`}
          placeholder="Amount in ₹"
          inputMode="decimal"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <button type="submit" className="quiet" disabled={!amount}>
          Put in
        </button>
        <button type="button" className="quiet" disabled={!amount} onClick={() => add(-1)}>
          Take out
        </button>
      </form>
    </li>
  );
}

function GoalForm({ goal, onDone }: { goal?: Goal; onDone: () => void }) {
  const save = useSave();
  const say = useNotice();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const target = parseRupees(String(form.get("target")));
    if (!target || target < 0) {
      say("Enter the target as a number above zero, such as 50000.");
      return;
    }
    const body = { name: form.get("name"), target_paise: target, due: form.get("due") || null };
    const saved = goal
      ? await save("PUT", `/goals/${goal.id}`, body)
      : await save("POST", "/goals", body);
    if (saved) onDone();
  };
  return (
    <form className="panel fields" onSubmit={submit}>
      <label>
        What for
        <input name="name" required maxLength={60} autoFocus defaultValue={goal?.name} />
      </label>
      <label>
        Target in ₹
        <input
          name="target"
          inputMode="decimal"
          required
          defaultValue={goal ? goal.target_paise / 100 : ""}
        />
      </label>
      <label>
        Needed by (optional)
        <input name="due" type="date" defaultValue={goal?.due ?? ""} />
      </label>
      <div className="actions">
        <button type="submit">Save goal</button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
        {goal && (
          <ConfirmButton
            label="Delete goal"
            question="Delete this goal and its history?"
            confirm="Delete"
            onConfirm={async () => {
              if (await save("DELETE", `/goals/${goal.id}`)) onDone();
            }}
          />
        )}
      </div>
    </form>
  );
}
