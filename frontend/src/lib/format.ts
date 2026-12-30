/** Amounts travel as whole paise. These helpers are the only place they become text. */

const exact = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
});
const whole = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

/** ₹1,23,456.78 */
export const rupees = (paise: number) => exact.format(paise / 100);

/** ₹1,23,457, for headlines where the paise are noise. */
export const roundRupees = (paise: number) => whole.format(Math.round(paise / 100) || 0);

/** ₹40K or ₹1.5L, for chart axes. */
export function compactRupees(paise: number): string {
  const value = Math.abs(paise) / 100;
  const sign = paise < 0 ? "-" : "";
  const trim = (n: number) => String(Math.round(n * 10) / 10);
  if (value >= 1e7) return `${sign}₹${trim(value / 1e7)}Cr`;
  if (value >= 1e5) return `${sign}₹${trim(value / 1e5)}L`;
  if (value >= 1e3) return `${sign}₹${trim(value / 1e3)}K`;
  return `${sign}₹${trim(value)}`;
}

/** Read what a person typed. Returns null when it is not an amount. */
export function parseRupees(text: string): number | null {
  const cleaned = text.replace(/[₹,\s]/g, "");
  const match = /^(-?)(\d{1,12})(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) return null;
  // Built from digits, because 1.15 * 100 is 114.99999999999999 in floating point.
  const paise = Number(match[2]) * 100 + Number((match[3] ?? "").padEnd(2, "0"));
  return match[1] ? -paise : paise;
}

const monthDate = (month: string) => new Date(`${month}-01T00:00:00`);

export const monthName = (month: string) =>
  monthDate(month).toLocaleDateString("en-IN", { month: "long", year: "numeric" });

export const shortMonth = (month: string) =>
  monthDate(month).toLocaleDateString("en-IN", { month: "short" });

export const dayName = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

export function shiftMonth(month: string, by: number): string {
  const [year = 0, number = 1] = month.split("-").map(Number);
  const index = year * 12 + number - 1 + by;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

/** Today in the person's own time zone, as YYYY-MM-DD. */
export const todayIso = () => new Date().toLocaleDateString("en-CA");

export function addDays(iso: string, days: number): string {
  const day = new Date(`${iso}T12:00:00`);
  day.setDate(day.getDate() + days);
  return day.toLocaleDateString("en-CA");
}

export const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString("en-IN")} ${count === 1 ? one : many}`;

/** Round axis steps: 1, 2 or 5 times a power of ten. The axis always includes zero. */
export function axisTicks(maxPaise: number, minPaise = 0, about = 4): number[] {
  const max = Math.max(maxPaise, 100);
  const min = Math.min(minPaise, 0);
  const rough = (max - min) / about;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? rough;
  const ticks = [];
  for (let tick = Math.floor(min / step) * step; tick < max + step; tick += step) ticks.push(tick);
  return ticks;
}
