import { type ReactNode, useEffect, useState } from "react";
import { rupees } from "../lib/format";
import type { Category, CategoryKind } from "../lib/types";

export function Page({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · Kharcha`;
  }, [title]);
  return (
    <>
      <header className="page-head">
        <h1>{title}</h1>
        {actions}
      </header>
      {children}
    </>
  );
}

export function Problem({ message }: { message: string | null }) {
  return message ? (
    <p className="problem" role="alert">
      {message}
    </p>
  ) : null;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

/** Money in is marked with a plus as well as a colour. */
export function Amount({ paise }: { paise: number }) {
  return (
    <span className={paise > 0 ? "amount in" : "amount"}>
      {paise > 0 ? "+" : ""}
      {rupees(paise)}
    </span>
  );
}

const KIND_NAMES: Record<CategoryKind, string> = {
  expense: "Spending",
  income: "Income",
  transfer: "Moving money",
};

export function CategoryOptions({
  categories,
  kinds = ["expense", "income", "transfer"],
}: {
  categories: Category[];
  kinds?: CategoryKind[];
}) {
  return kinds.map((kind) => (
    <optgroup key={kind} label={KIND_NAMES[kind]}>
      {categories
        .filter((category) => category.kind === kind)
        .map((category) => (
          <option key={category.id} value={category.id}>
            {category.name}
          </option>
        ))}
    </optgroup>
  ));
}

/** Asks for a second click, and says what will happen, before anything is deleted. */
export function ConfirmButton({
  label,
  question,
  confirm,
  onConfirm,
}: {
  label: string;
  question: string;
  confirm: string;
  onConfirm: () => void;
}) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" className="quiet" onClick={() => setAsking(true)}>
        {label}
      </button>
    );
  }
  return (
    <span className="confirm">
      <span>{question}</span>
      <button
        type="button"
        className="danger"
        autoFocus
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
      >
        {confirm}
      </button>
      <button type="button" className="quiet" onClick={() => setAsking(false)}>
        Keep
      </button>
    </span>
  );
}
