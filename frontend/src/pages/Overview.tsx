import { Link, useNavigate } from "react-router-dom";
import { CashflowChart, CategoryBars, RunningChart } from "../components/charts";
import { Empty, Page, Problem } from "../components/ui";
import { useData } from "../lib/api";
import { addDays, dayName, monthName, plural, roundRupees, shiftMonth, todayIso } from "../lib/format";
import { MonthPicker, useMonth } from "../lib/month";
import type { Account, Budget, MonthTotal, Overview, Recurring } from "../lib/types";

/** Without this, a statement that has not been imported would look like a month without spending. */
function NothingYet({ overview, onPick }: { overview: Overview; onPick: (month: string) => void }) {
  const last = overview.behind.map((item) => item.known_until.slice(0, 7)).sort().at(-1);
  return (
    <Empty title={`Nothing recorded in ${monthName(overview.month)}`}>
      <Behind overview={overview} />
      <div className="actions">
        {last && last < overview.month && (
          <button type="button" onClick={() => onPick(last)}>
            Show {monthName(last)}
          </button>
        )}
        <Link className="button quiet" to="/import">
          Import a statement
        </Link>
      </div>
    </Empty>
  );
}

function Behind({ overview }: { overview: Overview }) {
  return overview.behind.map(({ account, known_until }) => (
    <p key={account} className="hint">
      {account} is recorded up to {dayName(known_until)}
    </p>
  ));
}

/**
 * Part of a month is held against the same part of the one before, up to the last day that every
 * account is on record for. A month whose rent has yet to be imported would look like a cheap one.
 */
function comparison(overview: Overview): string {
  const { month, previous, behind, running, running_previous: earlier } = overview;
  const [now, before] = [month, previous.month].map((name) => monthName(name).split(" ")[0]);
  const shown = running.findLastIndex((paise) => paise !== null);
  if (shown < 0) return "Nothing recorded yet";
  if (previous.spending_paise === 0) return `Nothing recorded in ${before} to compare with`;
  if (earlier[0] === null) return `Nothing to compare with, as ${before} is only partly recorded`;
  const end = behind.map((item) => item.known_until).sort()[0];
  if (end && end < month) return `Not enough on record to compare with ${before}`;
  const day = end ? Number(end.slice(8, 10)) - 1 : shown;
  const whole = day === running.length - 1 || day >= earlier.length - 1;
  const then = whole ? previous.spending_paise : (earlier[day] ?? 0);
  const difference = (running[day] ?? 0) - then;
  const amount = `${roundRupees(Math.abs(difference))} ${difference > 0 ? "more" : "less"} than`;
  if (whole) return `${difference === 0 ? "The same as" : amount} ${before}`;
  return `By ${day + 1} ${now}, ${difference === 0 ? "the same as" : amount} in ${before}`;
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

      {overview.transactions === 0 ? (
        <NothingYet overview={overview} onPick={setMonth} />
      ) : (
        <section className="headline">
          <div className="headline-figure">
            <h2>Spent in {monthName(month)}</h2>
            <p className="hero">{roundRupees(total.spending_paise)}</p>
            <p>{comparison(overview)}</p>
            <Behind overview={overview} />
            <dl>
              <div>
                <dt>Income</dt>
                <dd>{roundRupees(total.income_paise)}</dd>
              </div>
              {total.income_paise > 0 && (
                <div>
                  <dt>{total.net_paise < 0 ? "Overspent" : "Left over"}</dt>
                  <dd>
                    {roundRupees(Math.abs(total.net_paise))}
                    {saved > 0 && <small> {saved}% of income</small>}
                  </dd>
                </div>
              )}
            </dl>
          </div>
          <RunningChart
            month={month}
            previousMonth={shiftMonth(month, -1)}
            current={overview.running}
            previous={overview.running_previous}
          />
        </section>
      )}

      <div className="columns">
        {overview.transactions > 0 && (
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
        )}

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

          {overview.merchants.length > 0 && (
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
          )}
        </div>
      </div>
    </Page>
  );
}
