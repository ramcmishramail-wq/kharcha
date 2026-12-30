import { Link, useNavigate } from "react-router-dom";
import { CashflowChart, CategoryBars, RunningChart } from "../components/charts";
import { Empty, Page, Problem } from "../components/ui";
import { useData } from "../lib/api";
import { addDays, dayName, monthName, plural, roundRupees, shiftMonth, todayIso } from "../lib/format";
import { MonthPicker, useMonth } from "../lib/month";
import type { Account, Budget, MonthTotal, Overview, Recurring } from "../lib/types";

function comparison(overview: Overview): string {
  const difference = overview.total.spending_paise - overview.previous.spending_paise;
  const before = monthName(overview.previous.month).split(" ")[0];
  if (overview.previous.spending_paise === 0) return `Nothing recorded in ${before} to compare with`;
  if (difference === 0) return `The same as ${before}`;
  return `${roundRupees(Math.abs(difference))} ${difference > 0 ? "more" : "less"} than ${before}`;
}

export function OverviewPage() {
  const [month, setMonth] = useMonth();
  const navigate = useNavigate();
  const accounts = useData<Account[]>("/accounts");
  const { data: overview, error } = useData<Overview>(`/overview?month=${month}`);
  const cashflow = useData<MonthTotal[]>(`/cashflow?month=${month}&months=12`);
  const budgets = useData<Budget[]>(`/budgets?month=${month}`);
  const recurring = useData<Recurring[]>("/recurring");

  if (accounts.data?.every((account) => account.transactions === 0)) {
    return (
      <Page title="Overview">
        <Empty title="No transactions yet">
          <p>Import a bank or card statement to see where your money goes.</p>
          <Link className="button" to="/import">
            Import a statement
          </Link>
        </Empty>
      </Page>
    );
  }
  if (!overview) {
    return (
      <Page title="Overview" actions={<MonthPicker />}>
        <Problem message={error} />
      </Page>
    );
  }

  const { total } = overview;
  const soon = addDays(todayIso(), 14);
  const due = (recurring.data ?? [])
    .filter((item) => item.active && item.last_paise < 0 && item.next_date <= soon)
    .sort((a, b) => a.next_date.localeCompare(b.next_date));
  const tight = (budgets.data ?? []).filter((budget) => budget.state !== "ok");
  const saved = total.income_paise > 0 ? Math.round((total.net_paise / total.income_paise) * 100) : 0;

  return (
    <Page title="Overview" actions={<MonthPicker />}>
      <Problem message={error} />
      {overview.needs_category > 0 && (
        <p className="nudge">
          {plural(overview.needs_category, "transaction")} this month{" "}
          {overview.needs_category === 1 ? "has" : "have"} no category.{" "}
          <Link to={`/transactions?category=none&month=${month}`}>Sort them</Link>
        </p>
      )}

      <section className="headline">
        <div className="headline-figure">
          <h2>Spent in {monthName(month)}</h2>
          <p className="hero">{roundRupees(total.spending_paise)}</p>
          <p>{comparison(overview)}</p>
          <dl>
            <div>
              <dt>Income</dt>
              <dd>{roundRupees(total.income_paise)}</dd>
            </div>
            <div>
              <dt>{total.net_paise < 0 ? "Overspent" : "Left over"}</dt>
              <dd>
                {roundRupees(Math.abs(total.net_paise))}
                {saved > 0 && <small> {saved}% of income</small>}
              </dd>
            </div>
          </dl>
        </div>
        <RunningChart
          month={month}
          previousMonth={shiftMonth(month, -1)}
          current={overview.running}
          previous={overview.running_previous}
        />
      </section>

      <div className="columns">
        <section>
          <h2>Where it went</h2>
          {total.spending_paise > 0 ? (
            <CategoryBars
              categories={overview.categories}
              onPick={(c) =>
                navigate(`/transactions?month=${month}&category=${c.category_id ?? "none"}`)
              }
            />
          ) : (
            <p className="hint">No spending in {monthName(month)}.</p>
          )}
        </section>

        <div className="stack">
          <section>
            <h2>Income and spending</h2>
            {cashflow.data && <CashflowChart months={cashflow.data} onPick={setMonth} />}
          </section>

          {tight.length > 0 && (
            <section>
              <h2>Budgets to watch</h2>
              <ul className="lines">
                {tight.map((budget) => (
                  <li key={budget.category_id}>
                    <Link to="/budgets">{budget.name}</Link>
                    <span>
                      {budget.state === "over"
                        ? `${roundRupees(budget.spent_paise - budget.available_paise)} over`
                        : `Heading for ${roundRupees((budget.projected_paise ?? 0) - budget.available_paise)} over`}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section>
            <h2>Due in the next two weeks</h2>
            {due.length === 0 ? (
              <p className="hint">No regular payments expected.</p>
            ) : (
              <ul className="lines">
                {due.map((item) => (
                  <li key={item.merchant}>
                    <span>
                      {item.merchant} <small>{dayName(item.next_date)}</small>
                    </span>
                    <span>
                      {item.varies && "about "}
                      {roundRupees(-(item.varies ? item.typical_paise : item.last_paise))}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h2>Biggest payees</h2>
            <ul className="lines">
              {overview.merchants.map((item) => (
                <li key={item.merchant}>
                  <Link
                    to={`/transactions?month=${month}&q=${encodeURIComponent(item.merchant)}`}
                  >
                    {item.merchant}
                  </Link>
                  <span>
                    {item.count > 1 && <small>{item.count} payments </small>}
                    {roundRupees(item.spending_paise)}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </Page>
  );
}
