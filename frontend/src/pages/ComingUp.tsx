import { Link } from "react-router-dom";
import { TrendChart } from "../components/charts";
import { Empty, Page, Problem } from "../components/ui";
import { useData } from "../lib/api";
import { addDays, dayName, monthName, roundRupees, todayIso } from "../lib/format";
import type { Forecast, Recurring } from "../lib/types";

const PER = { weekly: "week", monthly: "month", quarterly: "quarter", yearly: "year" } as const;

export function ComingUpPage() {
  const forecast = useData<Forecast | null>("/forecast?days=60");
  const { data, error } = useData<Recurring[]>("/recurring");
  const paying = data?.filter((item) => item.active && item.last_paise < 0) ?? [];
  const receiving = data?.filter((item) => item.active && item.last_paise > 0) ?? [];
  const stopped = data?.filter((item) => !item.active) ?? [];
  const yearly = paying.reduce((sum, item) => sum - item.yearly_paise, 0);

  return (
    <Page title="Coming up">
      <Problem message={error} />
      {data?.length === 0 && (
        <Empty title="No regular payments found yet">
          <p>Three payments to the same payee at a steady interval are enough to spot one.</p>
        </Empty>
      )}
      {forecast.data && <ForecastPanel forecast={forecast.data} />}
      {forecast.data === null && paying.length + receiving.length > 0 && (
        <p className="hint">
          Seeing where your balance is heading takes a bank account with four weeks of records, the
          last of them no more than 45 days old.
        </p>
      )}
      {paying.length > 0 && (
        <p className="lede regular">
          Regular payments cost about {roundRupees(yearly / 12)} a month, or {roundRupees(yearly)} a
          year.
        </p>
      )}
      <Group title="Going out" items={paying} />
      <Group title="Coming in" items={receiving} />
      <Group title="Seems to have stopped" items={stopped} />
    </Page>
  );
}

function ForecastPanel({ forecast }: { forecast: Forecast }) {
  const today = todayIso();
  const end = forecast.balances.at(-1) ?? 0;
  return (
    <section className="panel">
      <h2>Your balance over the next 60 days</h2>
      <p className={forecast.lowest_paise < 0 ? "problem" : "hint"}>
        {forecast.lowest_paise < 0
          ? `Heading below zero, to ${roundRupees(forecast.lowest_paise)} on ${dayName(forecast.lowest_date)}.`
          : `Lowest on ${dayName(forecast.lowest_date)}, at ${roundRupees(forecast.lowest_paise)}. Near ${roundRupees(end)} by the end.`}
      </p>
      <TrendChart
        name="Expected balance"
        head="Day"
        points={forecast.balances.map((value, index) => {
          const day = addDays(today, index);
          const events = forecast.events.filter((event) => event.date === day);
          return {
            label: dayName(day),
            tick: index % 14 === 0 ? dayName(day).replace(/ \d{4}$/, "") : null,
            value,
            note: events.map((event) => event.merchant).join(", "),
          };
        })}
      />
      <p className="hint">
        An estimate for all accounts together. Regular payments fall on their due dates, and
        everything else is spread at {roundRupees(Math.abs(forecast.daily_paise))} a day{" "}
        {forecast.daily_paise > 0 ? "coming in" : "going out"}, the average of the last 90 days
        {forecast.guessed_from
          ? ` on record. Not every day since ${dayName(forecast.guessed_from)} is on record yet, so those are estimated too.`
          : "."}
      </p>
    </section>
  );
}

function Group({ title, items }: { title: string; items: Recurring[] }) {
  if (items.length === 0) return null;
  return (
    <section>
      <h2>{title}</h2>
      <div className="scroll">
        <table className="ledger due">
          <thead>
            <tr>
              <th>Payee</th>
              <th>Amount</th>
              <th>{title.startsWith("Seems") ? "Was due" : "Next"}</th>
              <th className="number">Per year</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={`${item.merchant}${item.last_paise > 0}`}>
                <td className="payee">
                  <Link to={`/transactions?q=${encodeURIComponent(item.merchant)}`}>
                    {item.merchant}
                  </Link>
                  <small>{item.category ?? "No category"}</small>
                </td>
                <td className="each">
                  {item.varies && "About "}
                  {roundRupees(Math.abs(item.varies ? item.typical_paise : item.last_paise))} a{" "}
                  {PER[item.rhythm]}
                  {item.previous_paise !== null && item.changed_on && (
                    <small>
                      {Math.abs(item.last_paise) > Math.abs(item.previous_paise) ? "Up" : "Down"} from{" "}
                      {roundRupees(Math.abs(item.previous_paise))} in{" "}
                      {monthName(item.changed_on.slice(0, 7))}
                    </small>
                  )}
                </td>
                <td className="date" data-label={title.startsWith("Seems") ? "Was due" : "Next"}>
                  {dayName(item.next_date)}
                </td>
                <td className="number">{roundRupees(Math.abs(item.yearly_paise))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
