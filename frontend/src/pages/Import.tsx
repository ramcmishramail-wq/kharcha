import { type DragEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Amount, ConfirmButton, Page, Problem } from "../components/ui";
import { request, useData, useNotice, useSave } from "../lib/api";
import { dayName, plural } from "../lib/format";
import type { Account, Category, ImportBatch, ImportPreview } from "../lib/types";
import { AccountForm } from "./Setup";

const upload = (accountId: number, file: File) => {
  const body = new FormData();
  body.set("account_id", String(accountId));
  body.set("file", file);
  return body;
};

export function ImportPage() {
  const accounts = useData<Account[]>("/accounts");
  const history = useData<ImportBatch[]>("/imports");
  const [accountId, setAccountId] = useState<number | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const save = useSave();
  const say = useNotice();

  const chosen = accountId ?? accounts.data?.[0]?.id ?? null;

  useEffect(() => {
    setPreview(null);
    setError(null);
    if (!file || chosen === null) return;
    const controller = new AbortController();
    request<ImportPreview>("/imports/preview", {
      method: "POST",
      body: upload(chosen, file),
      signal: controller.signal,
    })
      .then(setPreview)
      .catch((problem: Error) => {
        if (!controller.signal.aborted) setError(problem.message);
      });
    return () => controller.abort();
  }, [file, chosen]);

  const commit = async () => {
    if (!file || chosen === null) return;
    setBusy(true);
    const saved = await save<ImportBatch>("POST", "/imports", upload(chosen, file));
    setBusy(false);
    if (saved) {
      say(`${plural(saved.result.added, "transaction")} imported.`);
      setFile(null);
    }
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) setFile(dropped);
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
          <select value={chosen ?? ""} onChange={(e) => setAccountId(Number(e.target.value))}>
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
            accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              // Lets the same file be chosen again after it has been fixed.
              e.target.value = "";
            }}
          />
          <strong>{file ? file.name : "Choose a statement, or drop it here"}</strong>
          <span>CSV or tab-separated, up to 5 MB. It is read on this computer only.</span>
        </label>
      </div>
      <Problem message={error} />
      {preview && <PreviewPanel preview={preview} busy={busy} onCommit={commit} />}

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
  busy,
  onCommit,
}: {
  preview: ImportPreview;
  busy: boolean;
  onCommit: () => void;
}) {
  const categories = useData<Category[]>("/categories").data ?? [];
  const names = new Map(categories.map((c) => [c.id, c.name]));
  const breaks = new Set(preview.balance_breaks);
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
            {busy ? "Importing…" : `Import ${plural(preview.new, "transaction")}`}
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
            The balance does not add up at {breaks.size === 1 ? "line" : "lines"}{" "}
            {[...breaks].slice(0, 8).join(", ")}
            {breaks.size > 8 && " and more"}. A row may be missing or misread there.
          </li>
        )}
        {preview.date_is_guess && (
          <li className="warn">
            The dates could be read with the day or the month first. They are read with the day
            first. Check them below.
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
              <li key={row.line}>
                Line {row.line}: {row.reason}. <code>{row.text}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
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
              <tr key={row.line} className={row.duplicate ? "duplicate" : ""}>
                <td className="date">{dayName(row.date)}</td>
                <td className="payee">
                  {row.merchant}
                  <small title={row.description}>{row.description}</small>
                </td>
                <td>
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
