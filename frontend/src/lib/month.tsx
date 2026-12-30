import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { monthName, shiftMonth } from "./format";

const now = () => {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
};

const MonthContext = createContext<[string, (month: string) => void]>([now(), () => {}]);

/** One chosen month for the whole app, so moving between pages keeps your place. */
export function MonthProvider({ children }: { children: ReactNode }) {
  const [month, setMonth] = useState(() => sessionStorage.getItem("month") ?? now());
  useEffect(() => sessionStorage.setItem("month", month), [month]);
  return <MonthContext.Provider value={[month, setMonth]}>{children}</MonthContext.Provider>;
}

export const useMonth = () => useContext(MonthContext);

export function MonthPicker() {
  const [month, setMonth] = useMonth();
  const current = now();
  return (
    <div className="month-picker">
      <button
        type="button"
        aria-label="Previous month"
        onClick={() => setMonth(shiftMonth(month, -1))}
      >
        ‹
      </button>
      <strong aria-live="polite">{monthName(month)}</strong>
      <button
        type="button"
        aria-label="Next month"
        disabled={month >= current}
        onClick={() => setMonth(shiftMonth(month, 1))}
      >
        ›
      </button>
      {month !== current && (
        <button type="button" className="link" onClick={() => setMonth(current)}>
          This month
        </button>
      )}
    </div>
  );
}
