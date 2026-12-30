import { type DragEvent, type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { StatementCheck } from "../components/StatementCheck";
import { Amount, ConfirmButton, Page, Problem } from "../components/ui";
import { ApiError, request, useData, useNotice, useSave } from "../lib/api";
import { dayName, plural } from "../lib/format";
import type { Account, Category, ImportBatch, ImportPreview } from "../lib/types";
import { AccountForm } from "./Setup";

/** What the person says about a file that the app cannot tell, or got wrong. */
interface Reading {
  password: string;
  // Null leaves it to the server, which reads the file like the last one of its kind.
  order: "day" | "month" | null;
  swap: boolean | null;
}
const AS_BEFORE: Reading = { password: "", order: null, swap: null };

const upload = (accountId: number, file: File, { password, order, swap }: Reading) => {
  const body = new FormData();
  body.set("account_id", String(accountId));
  body.set("file", file);
  if (order) body.set("order", order);
  if (swap !== null) body.set("swap", String(swap));
  if (password) body.set("password", password);
  return body;
};

export function ImportPage() {
  const accounts = useData<Account[]>("/accounts");
  const history = useData<ImportBatch[]>("/imports");
  const [accountId, setAccountId] = useState<number | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The password goes with the file and is then forgotten, here and on the server.
  const [reading, setReading] = useState(AS_BEFORE);
  const [locked, setLocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const save = useSave();
  const say = useNotice();

  const chosen = accountId ?? accounts.data?.[0]?.id ?? null;
  const account = accounts.data?.find((one) => one.id === chosen);

  useEffect(() => {
    setError(null);
    setLocked(false);
    if (!file || chosen === null) {
      setPreview(null);
      return;
    }
    setBusy(true);
    const controller = new AbortController();
    request<ImportPreview>("/imports/preview", {
      method: "POST",
      body: upload(chosen, file, reading),
      signal: controller.signal,
    })
      .then((read) => {
        setPreview(read);
        setBusy(false);
      })
      .catch((problem: Error) => {
        if (controller.signal.aborted) return;
        setPreview(null);
        setBusy(false);
        setError(problem.message);
        setLocked(problem instanceof ApiError && problem.status === 423);
      });
    return () => controller.abort();
  }, [file, chosen, reading]);

  const pick = (next: File | null) => {
    setPreview(null);
    setReading(AS_BEFORE);
    setFile(next);
  };

  const unlock = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password"));
    setReading({ ...reading, password });
  };

  const commit = async () => {
    if (!file || chosen === null) return;
    setBusy(true);
    const saved = await save<ImportBatch>("POST", "/imports", upload(chosen, file, reading));
    setBusy(false);
    if (saved) {
      say(`${plural(saved.result.added, "transaction")} imported.`);
      pick(null);
    }
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) pick(dropped);
  };

  if (accounts.data?.length === 0) {
    return (
      <Page title="Import a statement">
        <section className="panel">
          <h2>First, which account is it from?</h2>
          <p className="hint">You can add more accounts later.</p>
          <AccountForm onDone={() => {}} />
        </section>
      </Page>
    );
  }

  return (
    <Page title="Import a statement">
      <Problem message={accounts.error} />
      <div className="import-start">
        <label>
          Account
          <select value={chosen ?? ""} onChange={(e) => {
              setPreview(null);
              setAccountId(Number(e.target.value));
            }}>
            {accounts.data?.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </select>
        </label>
        <label
          className={over ? "drop over" : "drop"}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={drop}
        >
          <input
            type="file"
            accept=".csv,.tsv,.txt,.xls,.xlsx,.pdf"
            onChange={(e) => {
              pick(e.target.files?.[0] ?? null);
              // Lets the same file be chosen again after it has been fixed.
              e.target.value = "";
            }}
          />
          <strong>{file ? file.name : "Choose a statement, or drop it here"}</strong>
          <span>CSV, Excel or PDF, up to 5 MB. It is read on this computer only.</span>
        </label>
      </div>
      <Problem message={error} />
      {locked && (
        <form className="inline" onSubmit={unlock}>
          <input
            name="password"
            type="password"
            aria-label="Password for this file"
            placeholder="Password"
            autoComplete="off"
            required
            autoFocus
          />
          <button type="submit">Open file</button>
        </form>
      )}
      {busy && !preview && (
        <p className="hint" role="status">
          Reading {file?.name}…
        </p>
      )}
      {!file && account && <StatementCheck account={account} />}
      {preview && (
        <PreviewPanel
          preview={preview}
          reading={reading}
          busy={busy}
          onRead={setReading}
          onCommit={commit}
        />
      )}

      <section className="history">
        <h2>Past imports</h2>
        {history.data?.length === 0 && <p className="hint">Nothing imported yet.</p>}
        <ul className="lines">
          {history.data?.map((batch) => (
            <li key={batch.id}>
              <span>
                {batch.filename}{" "}
                <small>
                  {accounts.data?.find((a) => a.id === batch.account_id)?.name},{" "}
                  {dayName(batch.created_at)}, {plural(batch.added, "transaction")}
                </small>
              </span>
              <ConfirmButton
                label="Undo"
                question={`Remove its ${plural(batch.added, "transaction")}, with any notes?`}
                confirm="Remove"
                onConfirm={async () => {
                  if (await save("DELETE", `/imports/${batch.id}`)) say("Import undone.");
                }}
              />
            </li>
          ))}
        </ul>
      </section>
    </Page>
  );
}

function PreviewPanel({
  preview,
  reading,
  busy,
  onRead,
  onCommit,
}: {
  preview: ImportPreview;
  reading: Reading;
  busy: boolean;
  onRead: (next: Reading) => void;
  onCommit: () => void;
}) {
  const categories = useData<Category[]>("/categories").data ?? [];
  const names = new Map(categories.map((c) => [c.id, c.name]));
  const breaks = new Set(preview.balance_breaks);
  const otherOrder = preview.date_order === "month" ? "day" : "month";
  const sorted = preview.rows.filter((row) => !row.duplicate && row.category_id !== null).length;

  return (
    <section className="panel">
      <div className="preview-head">
        <h2>
          {preview.new === 0
            ? "Everything in this file is already imported"
            : `${plural(preview.new, "new transaction")}`}
        </h2>
        {preview.new > 0 && (
          <button type="button" disabled={busy} onClick={onCommit}>
            {busy ? "Working…" : `Import ${plural(preview.new, "transaction")}`}
          </button>
        )}
      </div>
      <ul className="checks">
        {preview.duplicates > 0 && (
          <li>
            {plural(preview.duplicates, "row is", "rows are")} already here and will be skipped.
          </li>
        )}
        {preview.new > 0 && (
          <li>
            {sorted} of {preview.new} already have a category.
          </li>
        )}
        {preview.balances_checked > 0 && breaks.size === 0 && (
          <li>Every balance adds up, so no row is missing or misread.</li>
        )}
        {breaks.size > 0 && (
          <li className="warn">
            The balance does not add up at {[...breaks].slice(0, 6).join("; ")}
            {breaks.size > 6 && ` and ${breaks.size - 6} more`}. A row may be missing or misread there.
          </li>
        )}
        {preview.either_order && (
          <li className={preview.date_is_guess ? "warn" : ""}>
            {preview.date_is_guess
              ? `These dates fit two readings. The ${preview.date_order} is read first, so check them below.`
              : `The dates are read with the ${preview.date_order} first.`}{" "}
            <button
              type="button"
              className="link"
              onClick={() => onRead({ ...reading, order: otherOrder })}
            >
              Read the {otherOrder} first
            </button>
          </li>
        )}
      </ul>
      {preview.unreadable.length > 0 && (
        <details open={preview.unreadable.length <= 3}>
          <summary>
            {plural(preview.unreadable.length, "row")} could not be read and will be left out
          </summary>
          <ul className="unreadable">
            {preview.unreadable.map((row) => (
              <li key={row.place}>
                <span className="place">{row.place}</span>: {row.reason}. <code>{row.text}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      <label className="swap">
        <input
          type="checkbox"
          checked={reading.swap ?? preview.swapped}
          onChange={(e) => onRead({ ...reading, swap: e.target.checked })}
        />
        Money in and money out are the wrong way round, so swap them
      </label>
      <div className="scroll preview-rows">
        <table className="ledger">
          <thead>
            <tr>
              <th>Date</th>
              <th>Payee</th>
              <th>Category</th>
              <th className="number">Amount</th>
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((row) => (
              <tr key={row.place} className={row.duplicate ? "duplicate" : ""}>
                <td className="date">{dayName(row.date)}</td>
                <td className="payee">
                  {row.merchant}
                  <small title={row.description}>{row.description}</small>
                </td>
                <td className="category">
                  {row.duplicate
                    ? "Already imported"
                    : row.category_id === null
                      ? "–"
                      : names.get(row.category_id)}
                </td>
                <td className="number">
                  <Amount paise={row.amount_paise} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {preview.new === 0 && <Link to="/transactions">See your transactions</Link>}
    </section>
  );
}
