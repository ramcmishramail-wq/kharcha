export interface Account {
  id: number;
  name: string;
  kind: "bank" | "card" | "cash";
  opening_paise: number;
  balance_paise: number;
  transactions: number;
  last_date: string | null;
  /** How the balance compares with the one the bank printed. Null where none is printed. */
  check: {
    as_of: string;
    stated_paise: number;
    ledger_paise: number;
    opening_paise: number;
    gaps: { kind: "missing" | "extra"; after: string; before: string; amount_paise: number }[];
  } | null;
}

export type CategoryKind = "expense" | "income" | "transfer";

export interface Category {
  id: number;
  name: string;
  kind: CategoryKind;
}

export type Source = "none" | "rule" | "learned" | "manual" | "transfer" | "split";

export interface Transaction {
  id: number;
  account_id: number;
  account: string;
  date: string;
  description: string;
  merchant: string;
  amount_paise: number;
  category_id: number | null;
  category: string | null;
  category_source: Source;
  confidence: number | null;
  /** Whether the other half of a transfer is on record as well. */
  matched: boolean;
  note: string;
  splits: { category_id: number; amount_paise: number }[];
}

export interface TransactionPage {
  items: Transaction[];
  total: number;
  money_in_paise: number;
  money_out_paise: number;
}

export interface RuleBody {
  match: "contains" | "merchant" | "regex";
  pattern: string;
  direction: "any" | "in" | "out";
  min_paise: number | null;
  max_paise: number | null;
  category_id: number;
}

export interface Rule extends RuleBody {
  id: number;
  position: number;
}

export interface ImportPreview {
  columns: Record<string, string>;
  date_format: string;
  date_order: "day" | "month" | null;
  /** The dates fit both orders. It is a guess when no earlier file or choice settled it. */
  either_order: boolean;
  date_is_guess: boolean;
  swapped: boolean;
  new: number;
  duplicates: number;
  balances_checked: number;
  balance_breaks: string[];
  unreadable: { place: string; reason: string; text: string }[];
  rows: {
    place: string;
    date: string;
    description: string;
    merchant: string;
    amount_paise: number;
    category_id: number | null;
    category_source: Source;
    duplicate: boolean;
  }[];
}

export interface ImportBatch {
  id: number;
  account_id: number;
  filename: string;
  created_at: string;
  added: number;
  duplicates: number;
  unreadable: number;
}

export interface Budget {
  category_id: number;
  name: string;
  limit_paise: number;
  rollover: boolean;
  carried_paise: number;
  available_paise: number;
  spent_paise: number;
  projected_paise: number | null;
  state: "ok" | "at_risk" | "over";
}

export interface MonthTotal {
  month: string;
  income_paise: number;
  spending_paise: number;
  net_paise: number;
}

export interface CategoryTotal {
  category_id: number | null;
  name: string;
  spending_paise: number;
  count: number;
  usual_paise: number | null;
}

export interface Overview {
  month: string;
  total: MonthTotal;
  previous: MonthTotal;
  transactions: number;
  needs_category: number;
  categories: CategoryTotal[];
  merchants: { merchant: string; spending_paise: number; count: number }[];
  running: (number | null)[];
  running_previous: (number | null)[];
  /** Accounts whose records stop before the month does, or before today. */
  behind: { account: string; known_until: string }[];
}

export interface Recurring {
  merchant: string;
  category: string | null;
  rhythm: "weekly" | "monthly" | "quarterly" | "yearly";
  payments: number;
  last_date: string;
  last_paise: number;
  typical_paise: number;
  varies: boolean;
  previous_paise: number | null;
  changed_on: string | null;
  next_date: string;
  active: boolean;
  yearly_paise: number;
}

export interface NetWorth {
  month: string;
  owned_paise: number;
  owed_paise: number;
  net_paise: number;
}

export interface Holding {
  id: number;
  name: string;
  kind: "asset" | "debt";
  values: { id: number; date: string; value_paise: number }[];
}

export interface Goal {
  id: number;
  name: string;
  target_paise: number;
  due: string | null;
  saved_paise: number;
  months_left: number | null;
  monthly_paise: number | null;
  state: "open" | "saving" | "reached" | "late";
}

export interface Goals {
  goals: Goal[];
  usual_left_over_paise: number | null;
}

export interface Forecast {
  start_paise: number;
  daily_paise: number;
  balances: number[];
  events: { date: string; merchant: string; amount_paise: number }[];
  lowest_paise: number;
  lowest_date: string;
  /** Days from here to today are not all on record yet, so some of them are estimated. */
  guessed_from: string | null;
}

export interface YearLine {
  category_id: number | null;
  name: string;
  months: number[];
  total_paise: number;
  previous_paise: number;
}

export interface Year {
  months: string[];
  income: YearLine[];
  spending: YearLine[];
}
