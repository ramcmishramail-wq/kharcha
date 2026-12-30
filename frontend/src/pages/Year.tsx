import { useState } from "react";
import { Link } from "react-router-dom";
import { Empty, Page, Problem } from "../components/ui";
import { useData } from "../lib/api";
import { monthName, roundRupees, shortMonth, todayIso } from "../lib/format";
import type { Year, YearLine } from "../lib/types";

/** The financial year a month falls in, named by the year it starts. */
const yearOf = (month: string) => Number(month.slice(0, 4)) - (month.slice(5) < "04" ? 1 : 0);
const yearName = (year: number) => `${year}–${String((year + 1) % 100).padStart(2, "0")}`;

const total = (lines: YearLine[], pick: (line: YearLine) => number) =>
  lines.reduce((sum, line) => sum + pick(line), 0);

export function YearPage() {
  const current = yearOf(todayIso());
  const [year, setYear] = useState(current);
  const { data, error } = useData<Year>(`/years/${year}`);
  const empty = data && data.income.length + data.spending.length === 0;
  // Months still to come would only push the others out of view.
  const shown = data?.months.findLastIndex(
    (month, index) =>
      month <= todayIso().slice(0, 7) ||
      [...data.income, ...data.spending].some((line) => line.months[index]),
  );
  const months = data?.months.slice(0, (shown ?? 0) + 1);

  return (
    <Page
      title="Year"
      actions={
        <div className="actions">
          <a className="button quiet" href={`/api/years/${year}/export`} download>
            Download CSV
          </a>
          <div className="month-picker">
            <button type="button" aria-label="Previous year" onClick={() => setYear(year - 1)}>
              ‹
            </button>
            <strong aria-live="polite">April {year} to March {year + 1}</strong>
            <button
              type="button"
              aria-label="Next year"
              disabled={year >= current}
              onClick={() => setYear(year + 1)}
            >
              ›
            </button>
          </div>
        </div>
      }
    >
      <Problem message={error} />
      {empty && <Empty title={`Nothing recorded in ${yearName(year)}`} />}
      {data && months && !empty && (
        <div className="scroll" role="region" aria-label="The year by category" tabIndex={0}>
          <table className="ledger year">
            <thead>
              <tr>
                <th scope="col">Category</th>
                <th scope="col">Total</th>
                <th scope="col">{yearName(year - 1)}</th>
                {months.map((month) => (
                  <th key={month} scope="col" title={monthName(month)}>
                    {shortMonth(month)}
                  </th>
                ))}
              </tr>
            </thead>
            <Group name="Income" lines={data.income} months={months} year={year} />
            <Group name="Spending" lines={data.spending} months={months} year={year} />
            <tbody>
              <Sum
                name="Left over"
                values={months.map(
                  (_, i) =>
                    total(data.income, (line) => line.months[i] ?? 0) -
                    total(data.spending, (line) => line.months[i] ?? 0),
                )}
                whole={
                  total(data.income, (line) => line.total_paise) -
                  total(data.spending, (line) => line.total_paise)
                }
                before={
                  total(data.income, (line) => line.previous_paise) -
                  total(data.spending, (line) => line.previous_paise)
                }
              />
            </tbody>
          </table>
        </div>
      )}
    </Page>
  );
}

function Money({ paise }: { paise: number }) {
  return paise === 0 ? <td className="none">–</td> : <td>{roundRupees(paise)}</td>;
}

function Sum({
  name,
  values,
  whole,
  before,
}: {
  name: string;
  values: number[];
  whole: number;
  before: number;
}) {
  return (
    <tr className="sum">
      <th scope="row">{name}</th>
      <Money paise={whole} />
      <Money paise={before} />
      {values.map((paise, index) => (
        <Money key={`${name}${index + 1}`} paise={paise} />
      ))}
    </tr>
  );
}

function Group({
  name,
  lines,
  months,
  year,
}: {
  name: string;
  lines: YearLine[];
  months: string[];
  year: number;
}) {
  const range = `start=${year}-04-01&end=${year + 1}-03-31`;
  return (
    <tbody>
      {lines.map((line) => (
        <tr key={line.category_id ?? "none"}>
          <th scope="row">
            <Link to={`/transactions?category=${line.category_id ?? "none"}&${range}`}>
              {line.name}
            </Link>
          </th>
          <Money paise={line.total_paise} />
          <Money paise={line.previous_paise} />
          {months.map((month, index) => (
            <Money key={month} paise={line.months[index] ?? 0} />
          ))}
        </tr>
      ))}
      <Sum
        name={name}
        values={months.map((_, index) => total(lines, (line) => line.months[index] ?? 0))}
        whole={total(lines, (line) => line.total_paise)}
        before={total(lines, (line) => line.previous_paise)}
      />
    </tbody>
  );
}
