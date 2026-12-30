import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import {
  axisTicks,
  compactRupees,
  monthName,
  plural,
  roundRupees,
  rupees,
  shortMonth,
} from "../lib/format";
import type { CategoryTotal, MonthTotal } from "../lib/types";

const PAD = { top: 12, right: 12, bottom: 26, left: 48 };

/** Charts are drawn at their real size, so text never stretches with the page. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.floor(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

function Legend({ items }: { items: { name: string; className: string }[] }) {
  return (
    <ul className="legend">
      {items.map((item) => (
        <li key={item.name}>
          <span className={`swatch ${item.className}`} aria-hidden="true" />
          {item.name}
        </li>
      ))}
    </ul>
  );
}

function Grid({
  ticks,
  y,
  width,
}: {
  ticks: number[];
  y: (paise: number) => number;
  width: number;
}) {
  return ticks.map((tick) => (
    <g key={tick}>
      <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} />
      <text className="tick" x={PAD.left - 8} y={y(tick) + 4} textAnchor="end">
        {compactRupees(tick)}
      </text>
    </g>
  ));
}

function Tip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  const left = Math.min(Math.max(x, 90), Math.max(width - 90, 90));
  return (
    <div className="tip" style={{ left }}>
      {children}
    </div>
  );
}

function TableView({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="table-view">
      <summary>Show as a table</summary>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {head.map((name) => (
                <th key={name} scope="col">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row[0]}>
                {row.map((cell, index) => (
                  <td key={head[index]}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** Spending so far this month against the same days last month. */
export function RunningChart({
  month,
  previousMonth,
  current,
  previous,
}: {
  month: string;
  previousMonth: string;
  current: (number | null)[];
  previous: (number | null)[];
}) {
  const [ref, width] = useWidth();
  const [day, setDay] = useState<number | null>(null);
  const height = 230;
  const days = Math.max(current.length, previous.length);
  const values = [...current, ...previous].filter((v) => v !== null);
  const ticks = axisTicks(Math.max(...values, 0));
  const top = ticks[ticks.length - 1] ?? 1;
  const x = (index: number) =>
    PAD.left + 6 + (index / Math.max(days - 1, 1)) * (width - PAD.left - PAD.right - 12);
  // A refund on the 1st can start a month below zero.
  const y = (paise: number) =>
    height - PAD.bottom - (Math.max(paise, 0) / top) * (height - PAD.top - PAD.bottom);
  const path = (series: (number | null)[]) =>
    series
      .flatMap((value, index) => (value === null ? [] : [`${x(index)},${y(value)}`]))
      .map((point, index) => `${index ? "L" : "M"}${point}`)
      .join("");
  const firstIndex = current.findIndex((value) => value !== null);
  const lastIndex = current.findLastIndex((value) => value !== null);
  const last = current[lastIndex];
  const pick = (clientX: number, box: DOMRect) => {
    const ratio = (clientX - box.left - PAD.left - 6) / (width - PAD.left - PAD.right - 12);
    setDay(Math.min(days - 1, Math.max(0, Math.round(ratio * (days - 1)))));
  };
  const cell = (value: number | null | undefined) =>
    value === null || value === undefined ? "–" : roundRupees(value);

  return (
    <div className="chart">
      <Legend
        items={[
          { name: monthName(month), className: "s1" },
          { name: monthName(previousMonth), className: "muted" },
        ]}
      />
      <div ref={ref} className="plot" style={{ height }}>
        {width > 0 && (
          <svg
            width={width}
            height={height}
            role="img"
            tabIndex={0}
            aria-label={`Running total of spending in ${monthName(month)} compared with ${monthName(previousMonth)}. Use the arrow keys to read each day.`}
            onPointerMove={(e) => pick(e.clientX, e.currentTarget.getBoundingClientRect())}
            onPointerLeave={() => setDay(null)}
            onBlur={() => setDay(null)}
            onKeyDown={(e) => {
              const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
              if (!step) return;
              e.preventDefault();
              setDay((d) => Math.min(days - 1, Math.max(0, (d ?? (step > 0 ? -1 : days)) + step)));
            }}
          >
            <Grid ticks={ticks} y={y} width={width} />
            {[0, 7, 14, 21, 28].map((index) => (
              <text
                key={index}
                className="tick"
                x={x(index)}
                y={height - 8}
                textAnchor="middle"
              >
                {index + 1}
              </text>
            ))}
            {day !== null && (
              <line
                className="crosshair"
                x1={x(day)}
                x2={x(day)}
                y1={PAD.top}
                y2={height - PAD.bottom}
              />
            )}
            <path className="line muted" d={path(previous)} />
            {lastIndex > firstIndex && (
              <path
                className="area"
                d={`${path(current)}L${x(lastIndex)},${y(0)}L${x(firstIndex)},${y(0)}Z`}
              />
            )}
            <path className="line s1" d={path(current)} />
            {typeof last === "number" && (
              <circle className="dot s1" cx={x(lastIndex)} cy={y(last)} r={5} />
            )}
          </svg>
        )}
        {day !== null && (
          <Tip x={x(day)} width={width}>
            <b>Day {day + 1}</b>
            <span>
              {shortMonth(month)} <b>{cell(current[day])}</b>
            </span>
            <span>
              {shortMonth(previousMonth)} <b>{cell(previous[day])}</b>
            </span>
          </Tip>
        )}
      </div>
      <TableView
        head={["Day", monthName(month), monthName(previousMonth)]}
        rows={Array.from({ length: days }, (_, i) => [i + 1, cell(current[i]), cell(previous[i])])}
      />
    </div>
  );
}

export interface Point {
  label: string;
  /** Text under the axis, or null for a point that goes unlabelled. */
  tick: string | null;
  value: number;
  note?: string;
}

/** One line over time. The title of the section around it says what the line is. */
export function TrendChart({
  name,
  head,
  points,
}: {
  name: string;
  head: string;
  points: Point[];
}) {
  const [ref, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const height = 220;
  const values = points.map((point) => point.value);
  const ticks = axisTicks(Math.max(...values, 0), Math.min(...values, 0));
  const top = ticks.at(-1) ?? 1;
  const bottom = ticks[0] ?? 0;
  const base = height - PAD.bottom;
  const inner = width - PAD.left - PAD.right - 28;
  const last = points.length - 1;
  const x = (index: number) => PAD.left + 14 + (index / Math.max(last, 1)) * inner;
  const y = (paise: number) => base - ((paise - bottom) / (top - bottom)) * (base - PAD.top);
  const path = values.map((value, index) => `${index ? "L" : "M"}${x(index)},${y(value)}`).join("");
  const focused = at === null ? undefined : points[at];
  const end = points[last];

  return (
    <div className="chart">
      <div ref={ref} className="plot" style={{ height }}>
        {width > 0 && end && (
          <svg
            width={width}
            height={height}
            role="img"
            tabIndex={0}
            aria-label={`${name}, from ${points[0]?.label} to ${end.label}, ending at ${roundRupees(end.value)}. Use the arrow keys to read each point.`}
            onPointerMove={(e) => {
              const left = e.currentTarget.getBoundingClientRect().left;
              const ratio = (e.clientX - left - PAD.left - 14) / inner;
              setAt(Math.min(last, Math.max(0, Math.round(ratio * last))));
            }}
            onPointerLeave={() => setAt(null)}
            onBlur={() => setAt(null)}
            onKeyDown={(e) => {
              const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
              if (!step) return;
              e.preventDefault();
              setAt((old) =>
                Math.min(last, Math.max(0, (old ?? (step > 0 ? -1 : last + 1)) + step)),
              );
            }}
          >
            <Grid ticks={ticks} y={y} width={width} />
            {points.map(
              (point, index) =>
                point.tick && (
                  <text
                    key={point.label}
                    className="tick"
                    x={x(index)}
                    y={height - 8}
                    textAnchor="middle"
                  >
                    {point.tick}
                  </text>
                ),
            )}
            {bottom < 0 && (
              <line className="zero" x1={PAD.left} x2={width - PAD.right} y1={y(0)} y2={y(0)} />
            )}
            {at !== null && (
              <line className="crosshair" x1={x(at)} x2={x(at)} y1={PAD.top} y2={base} />
            )}
            <path className="area" d={`${path}L${x(last)},${y(0)}L${x(0)},${y(0)}Z`} />
            <path className="line s1" d={path} />
            <circle className="dot s1" cx={x(last)} cy={y(end.value)} r={5} />
          </svg>
        )}
        {focused && at !== null && (
          <Tip x={x(at)} width={width}>
            <b>{focused.label}</b>
            <span>
              {name} <b>{roundRupees(focused.value)}</b>
            </span>
            {focused.note && <span>{focused.note}</span>}
          </Tip>
        )}
      </div>
      <TableView
        head={[head, name]}
        rows={points.map((point) => [point.label, rupees(point.value)])}
      />
    </div>
  );
}

function column(x: number, y: number, width: number, base: number) {
  const radius = Math.min(4, base - y, width / 2);
  return `M${x},${base}V${y + radius}Q${x},${y} ${x + radius},${y}H${x + width - radius}Q${x + width},${y} ${x + width},${y + radius}V${base}Z`;
}

/** Income and spending side by side for each month. */
export function CashflowChart({
  months,
  onPick,
}: {
  months: MonthTotal[];
  onPick: (month: string) => void;
}) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const height = 230;
  const most = Math.max(0, ...months.flatMap((m) => [m.income_paise, m.spending_paise]));
  const ticks = axisTicks(most);
  const top = ticks[ticks.length - 1] ?? 1;
  const base = height - PAD.bottom;
  const y = (paise: number) => base - (Math.max(paise, 0) / top) * (base - PAD.top);
  const band = (width - PAD.left - PAD.right) / months.length;
  const bar = Math.min(18, Math.max(3, band * 0.32));
  const focused = hover === null ? undefined : months[hover];

  return (
    <div className="chart">
      <Legend
        items={[
          { name: "Income", className: "s1" },
          { name: "Spending", className: "s2" },
        ]}
      />
      <div ref={ref} className="plot" style={{ height }} onPointerLeave={() => setHover(null)}>
        {width > 0 && (
          <svg width={width} height={height} role="group" aria-label="Income and spending by month">
            <Grid ticks={ticks} y={y} width={width} />
            {months.map((month, index) => {
              const middle = PAD.left + band * (index + 0.5);
              return (
                <g
                  key={month.month}
                  className={hover === null || hover === index ? "month" : "month dim"}
                  role="button"
                  tabIndex={0}
                  aria-label={`${shortMonth(month.month)} ${month.month.slice(0, 4)}: income ${roundRupees(month.income_paise)}, spending ${roundRupees(month.spending_paise)}. Open this month.`}
                  onPointerEnter={() => setHover(index)}
                  onFocus={() => setHover(index)}
                  onBlur={() => setHover(null)}
                  onClick={() => onPick(month.month)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onPick(month.month);
                    }
                  }}
                >
                  <rect
                    x={PAD.left + band * index}
                    y={PAD.top}
                    width={band}
                    height={height - PAD.top}
                    fill="transparent"
                  />
                  {month.income_paise > 0 && (
                    <path
                      className="fill s1"
                      d={column(middle - bar - 1, y(month.income_paise), bar, base)}
                    />
                  )}
                  {month.spending_paise > 0 && (
                    <path
                      className="fill s2"
                      d={column(middle + 1, y(month.spending_paise), bar, base)}
                    />
                  )}
                  {(band > 34 || index % 2 === months.length % 2) && (
                    <text className="tick" x={middle} y={height - 8} textAnchor="middle">
                      {shortMonth(month.month)}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
        {focused && hover !== null && (
          <Tip x={PAD.left + band * (hover + 0.5)} width={width}>
            <b>{monthName(focused.month)}</b>
            <span>
              Income <b>{roundRupees(focused.income_paise)}</b>
            </span>
            <span>
              Spending <b>{roundRupees(focused.spending_paise)}</b>
            </span>
            <span>
              Left over <b>{roundRupees(focused.net_paise)}</b>
            </span>
          </Tip>
        )}
      </div>
      <TableView
        head={["Month", "Income", "Spending", "Left over"]}
        rows={months.map((m) => [
          monthName(m.month),
          rupees(m.income_paise),
          rupees(m.spending_paise),
          rupees(m.net_paise),
        ])}
      />
    </div>
  );
}

/** One bar per category, with a tick where the recent average falls. */
export function CategoryBars({
  categories,
  onPick,
}: {
  categories: CategoryTotal[];
  onPick: (category: CategoryTotal) => void;
}) {
  const shown = categories.filter((c) => c.spending_paise > 0);
  const most = Math.max(1, ...shown.flatMap((c) => [c.spending_paise, c.usual_paise ?? 0]));
  const hasUsual = shown.some((c) => c.usual_paise);
  return (
    <>
      <ul className="bars">
        {shown.map((category) => {
          const usual = category.usual_paise;
          return (
            <li key={category.category_id ?? "none"}>
              <button
                type="button"
                onClick={() => onPick(category)}
                title={`${plural(category.count, "transaction")}${usual === null ? "" : `, usually ${roundRupees(usual)}`}`}
              >
                <span className="bar-name">{category.name}</span>
                <span className="bar-value">{roundRupees(category.spending_paise)}</span>
                <span className="bar-track">
                  <span
                    className="bar-fill"
                    style={{ width: `${(category.spending_paise / most) * 100}%` }}
                  />
                  {!!usual && usual > 0 && (
                    <span className="bar-usual" style={{ left: `${(usual / most) * 100}%` }} />
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {hasUsual && (
        <p className="hint">
          <span className="usual-key" aria-hidden="true" /> Average of the months before, up to three
        </p>
      )}
    </>
  );
}
