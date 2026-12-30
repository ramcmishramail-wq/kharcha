import { type FormEvent, useRef, useState } from "react";
import { CategoryOptions, ConfirmButton, Empty, Page, Problem } from "../components/ui";
import { request, useData, useNotice, useSave } from "../lib/api";
import { dayName, parseRupees, plural, rupees } from "../lib/format";
import type { Category, Rule, RuleBody, Transaction } from "../lib/types";

const MATCH = {
  contains: "Narration contains",
  merchant: "Payee is",
  regex: "Narration matches the pattern",
} as const;

function describe(rule: Rule): string {
  const parts: string[] = [];
  if (rule.direction !== "any") parts.push(rule.direction === "in" ? "money in" : "money out");
  if (rule.min_paise !== null) parts.push(`at least ${rupees(rule.min_paise)}`);
  if (rule.max_paise !== null) parts.push(`at most ${rupees(rule.max_paise)}`);
  return parts.length ? `, ${parts.join(", ")}` : "";
}

export function RulesPage() {
  const { data: rules, error } = useData<Rule[]>("/rules");
  const categories = useData<Category[]>("/categories").data ?? [];
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const save = useSave();
  const names = new Map(categories.map((c) => [c.id, c.name]));

  const move = (index: number, by: number) => {
    const ids = rules?.map((rule) => rule.id) ?? [];
    const [id] = ids.splice(index, 1);
    if (id === undefined) return;
    ids.splice(index + by, 0, id);
    save("PUT", "/rules/order", ids);
  };

  return (
    <Page
      title="Rules"
      actions={
        <button type="button" onClick={() => setEditing("new")}>
          Add a rule
        </button>
      }
    >
      <Problem message={error} />
      <p className="lede">
        The first rule that matches decides the category. Anything you set by hand is never changed.
      </p>
      {editing === "new" && (
        <RuleForm categories={categories} onDone={() => setEditing(null)} />
      )}
      {rules?.length === 0 && <Empty title="No rules yet" />}
      <ol className="rules">
        {rules?.map((rule, index) =>
          editing === rule.id ? (
            <li key={rule.id}>
              <RuleForm rule={rule} categories={categories} onDone={() => setEditing(null)} />
            </li>
          ) : (
            <li key={rule.id} className="rule">
              <span className="rule-text">
                {MATCH[rule.match]} <code>{rule.pattern}</code>
                {describe(rule)}
              </span>
              <strong>{names.get(rule.category_id)}</strong>
              <span className="actions">
                <button
                  type="button"
                  className="quiet"
                  aria-label={`Move ${rule.pattern} up`}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="quiet"
                  aria-label={`Move ${rule.pattern} down`}
                  disabled={index === rules.length - 1}
                  onClick={() => move(index, 1)}
                >
                  ↓
                </button>
                <button type="button" className="quiet" onClick={() => setEditing(rule.id)}>
                  Change
                </button>
                <ConfirmButton
                  label="Delete"
                  question="Delete this rule?"
                  confirm="Delete"
                  onConfirm={() => save("DELETE", `/rules/${rule.id}`)}
                />
              </span>
            </li>
          ),
        )}
      </ol>
    </Page>
  );
}

function RuleForm({
  rule,
  categories,
  onDone,
}: {
  rule?: Rule;
  categories: Category[];
  onDone: () => void;
}) {
  const form = useRef<HTMLFormElement>(null);
  const [trial, setTrial] = useState<{ matches: number; examples: Transaction[] } | null>(null);
  const save = useSave();
  const say = useNotice();

  const read = (): RuleBody | null => {
    if (!form.current?.reportValidity()) return null;
    const data = new FormData(form.current);
    const limit = (name: string) => String(data.get(name)).trim();
    const [low, high] = [limit("min"), limit("max")];
    const min_paise = low ? parseRupees(low) : null;
    const max_paise = high ? parseRupees(high) : null;
    if ((low && min_paise === null) || (high && max_paise === null)) {
      say("Enter amounts as numbers, such as 500, or leave them empty.");
      return null;
    }
    return {
      match: data.get("match") as RuleBody["match"],
      pattern: String(data.get("pattern")),
      direction: data.get("direction") as RuleBody["direction"],
      min_paise,
      max_paise,
      category_id: Number(data.get("category")),
    };
  };

  const test = async () => {
    const body = read();
    if (!body) return;
    try {
      setTrial(
        await request("/rules/test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      );
    } catch (error) {
      say((error as Error).message);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const body = read();
    if (!body) return;
    const saved = await save<{ recategorised: number }>(
      rule ? "PUT" : "POST",
      rule ? `/rules/${rule.id}` : "/rules",
      body,
    );
    if (saved) {
      say(`Rule saved. ${plural(saved.result.recategorised, "transaction")} changed category.`);
      onDone();
    }
  };

  return (
    <form ref={form} className="panel fields" onSubmit={submit} onChange={() => setTrial(null)}>
      <label>
        When
        <select name="match" defaultValue={rule?.match ?? "contains"}>
          <option value="contains">Narration contains</option>
          <option value="merchant">Payee is exactly</option>
          <option value="regex">Narration matches a regular expression</option>
        </select>
      </label>
      <label>
        Text to look for
        <input name="pattern" required maxLength={200} autoFocus defaultValue={rule?.pattern} />
      </label>
      <p className="hint">
        Looks at the start of words, so JIO finds “JIO PREPAID” and “JIOFIBER” but not “AJIO”.
      </p>
      <label>
        Direction
        <select name="direction" defaultValue={rule?.direction ?? "any"}>
          <option value="any">Money in or out</option>
          <option value="out">Money out</option>
          <option value="in">Money in</option>
        </select>
      </label>
      <label>
        At least, in ₹
        <input
          name="min"
          inputMode="decimal"
          placeholder="Any"
          defaultValue={rule?.min_paise != null ? rule.min_paise / 100 : ""}
        />
      </label>
      <label>
        At most, in ₹
        <input
          name="max"
          inputMode="decimal"
          placeholder="Any"
          defaultValue={rule?.max_paise != null ? rule.max_paise / 100 : ""}
        />
      </label>
      <label>
        Category
        <select name="category" defaultValue={rule?.category_id}>
          <CategoryOptions categories={categories} />
        </select>
      </label>
      {trial && (
        <div className="trial" role="status">
          <p>
            Matches {plural(trial.matches, "transaction")}
            {trial.matches > trial.examples.length && `. The latest ${trial.examples.length}:`}
          </p>
          <ul>
            {trial.examples.map((item) => (
              <li key={item.id}>
                {dayName(item.date)}, {item.description}, {rupees(item.amount_paise)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="actions">
        <button type="submit">Save rule</button>
        <button type="button" className="quiet" onClick={test}>
          Try it
        </button>
        <button type="button" className="quiet" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}
