import { type FormEvent, useState } from "react";
import { TrendChart } from "../components/charts";
import { ConfirmButton, Page, Problem } from "../components/ui";
import { useData, useNotice, useSave } from "../lib/api";
import {
  dayName,
  monthName,
  parseRupees,
  roundRupees,
  rupees,
  shortMonth,
  todayIso,
} from "../lib/format";
import type { Account, Holding, NetWorth } from "../lib/types";

export function NetWorthPage() {
  const worth = useData<NetWorth[]>(`/net-worth?month=${todayIso().slice(0, 7)}&months=12`);
  const accounts = useData<Account[]>("/accounts");
  const holdings = useData<Holding[]>("/holdings");
  const save = useSave();
  // Leading months with nothing on record would draw a jump that never happened.
  const all = worth.data ?? [];
  const started = all.findIndex((month) => month.owned_paise || month.owed_paise);
  const series = started < 0 ? [] : all.slice(started);
  const last = series.at(-1);
  const first = series[0];
  const change = last && first ? last.net_paise - first.net_paise : 0;

  return (
    <Page title="Net worth">
      <Problem message={worth.error ?? holdings.error ?? accounts.error} />
      {last && first && (
        <section className="headline">
          <div className="headline-figure">
            <h2>Owned, less owed</h2>
            <p className="hero">{roundRupees(last.net_paise)}</p>
            {series.length > 1 && (
              <p>
                {change < 0 ? "Down" : "Up"} {roundRupees(Math.abs(change))} since the end of{" "}
                {monthName(first.month)}
              </p>
            )}
            <dl>
              <div>
                <dt>Owned</dt>
                <dd>{roundRupees(last.owned_paise)}</dd>
              </div>
              <div>
                <dt>Owed</dt>
                <dd>{roundRupees(last.owed_paise)}</dd>
              </div>
            </dl>
          </div>
          <TrendChart
            name="Net worth"
            head="End of"
            points={series.map((month, index) => ({
              label: monthName(month.month),
              tick: (series.length - 1 - index) % 2 === 0 ? shortMonth(month.month) : null,
              value: month.net_paise,
            }))}
          />
        </section>
      )}

      <section>
        <h2>From your accounts</h2>
        <ul className="lines">
          {accounts.data?.map((account) => (
            <li key={account.id}>
              <span>{account.name}</span>
              <span>{rupees(account.balance_paise)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h2>Everything else</h2>
        <p className="hint">
          Things without a statement here, such as a provident fund, gold or a loan. Record a new
          value whenever you check it.
        </p>
        <ul className="lines">
          {holdings.data?.map((holding) => (
            <HoldingLine key={holding.id} holding={holding} />
          ))}
        </ul>
        <form
          className="inline goal-form"
          onSubmit={async (event) => {
            event.preventDefault();
            const element = event.currentTarget;
            const form = new FormData(element);
            const body = { name: form.get("name"), kind: form.get("kind") };
            if (await save("POST", "/holdings", body)) element.reset();
          }}
        >
          <input name="name" aria-label="Name" placeholder="Name" required maxLength={60} />
          <select name="kind" aria-label="Owned or owed">
            <option value="asset">Something you own</option>
            <option value="debt">Something you owe</option>
          </select>
          <button type="submit" className="quiet">
            Add
          </button>
        </form>
      </section>
    </Page>
  );
}

function HoldingLine({ holding }: { holding: Holding }) {
  const [updating, setUpdating] = useState(false);
  const save = useSave();
  const say = useNotice();
  const latest = holding.values.at(-1);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = parseRupees(String(form.get("value")));
    if (value === null || value < 0) {
      say("Enter the value as a number, such as 150000. For a debt, enter what is still owed.");
      return;
    }
    const body = { date: form.get("date"), value_paise: value };
    if (await save("POST", `/holdings/${holding.id}/values`, body)) setUpdating(false);
  };

  return (
    <li>
      <span>
        {holding.name}{" "}
        <small>
          {holding.kind === "debt" ? "owed" : "owned"}
          {latest ? `, as of ${dayName(latest.date)}` : ", no value yet"}
        </small>
      </span>
      <span className="actions">
        {latest && rupees(holding.kind === "debt" ? -latest.value_paise : latest.value_paise)}
        <button
          type="button"
          className="quiet"
          aria-expanded={updating}
          aria-label={`Update ${holding.name}`}
          onClick={() => setUpdating(!updating)}
        >
          Update
        </button>
        <ConfirmButton
          label="Delete"
          question="Delete it with its past values?"
          confirm="Delete"
          onConfirm={() => save("DELETE", `/holdings/${holding.id}`)}
        />
      </span>
      {updating && (
        <form className="goal-form holding-actions" onSubmit={submit}>
          <input
            name="value"
            aria-label={`Value of ${holding.name}, in rupees`}
            placeholder={holding.kind === "debt" ? "Still owed, in ₹" : "Value in ₹"}
            inputMode="decimal"
            required
            autoFocus
          />
          <input
            name="date"
            type="date"
            aria-label="As of"
            required
            max={todayIso()}
            defaultValue={todayIso()}
          />
          <button type="submit">Save value</button>
        </form>
      )}
    </li>
  );
}
