import { Link } from "react-router-dom";
import { useSave } from "../lib/api";
import { dayName, plural, rupees } from "../lib/format";
import type { Account } from "../lib/types";

const SHOWN = 5;

const when = (after: string, before: string) =>
  after === before ? `on ${dayName(after)}` : `between ${dayName(after)} and ${dayName(before)}`;

/** Whether an account still agrees with the balances its bank printed and, if not, why. */
export function StatementCheck({ account }: { account: Account }) {
  const save = useSave();
  const { check } = account;
  if (!check) return null;

  const lateStart = check.opening_paise !== account.opening_paise;
  if (!lateStart && check.gaps.length === 0) {
    return (
      <ul className="checks">
        <li>Matches the bank’s balance on {dayName(check.as_of)}.</li>
      </ul>
    );
  }
  const useOpening = () =>
    save("PUT", `/accounts/${account.id}`, {
      name: account.name,
      kind: account.kind,
      opening_paise: check.opening_paise,
    });

  return (
    <ul className="checks">
      {check.stated_paise !== check.ledger_paise && (
        <li className="warn">
          On {dayName(check.as_of)} the bank’s balance was {rupees(check.stated_paise)}. Here it is{" "}
          {rupees(check.ledger_paise)}.
        </li>
      )}
      {lateStart && (
        <li className="warn">
          The first statement starts from {rupees(check.opening_paise)}, and this account from{" "}
          {rupees(account.opening_paise)}.{" "}
          <button type="button" className="link" onClick={useOpening}>
            Start from {rupees(check.opening_paise)}
          </button>
        </li>
      )}
      {check.gaps.slice(0, SHOWN).map((gap, index) => (
        <li key={index} className="warn">
          {gap.kind === "missing" ? (
            <>
              In all, {rupees(Math.abs(gap.amount_paise))}{" "}
              {gap.amount_paise > 0 ? "came in" : "went out"}{" "}
              {when(gap.after, gap.before)} and is not recorded here. A statement may be missing.
            </>
          ) : (
            <>
              {rupees(Math.abs(gap.amount_paise))} recorded {when(gap.after, gap.before)} is not in
              the bank’s balance, so it may be counted twice.{" "}
              <Link to={`/transactions?account_id=${account.id}&month=${gap.after.slice(0, 7)}`}>
                See that month
              </Link>
            </>
          )}
        </li>
      ))}
      {check.gaps.length > SHOWN && (
        <li className="warn">{plural(check.gaps.length - SHOWN, "more gap")} like this.</li>
      )}
    </ul>
  );
}
