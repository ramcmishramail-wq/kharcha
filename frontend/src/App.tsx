import { useEffect } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { SharedProvider } from "./lib/api";
import { MonthProvider } from "./lib/month";
import { BudgetsPage } from "./pages/Budgets";
import { ComingUpPage } from "./pages/ComingUp";
import { GoalsPage } from "./pages/Goals";
import { ImportPage } from "./pages/Import";
import { NetWorthPage } from "./pages/NetWorth";
import { OverviewPage } from "./pages/Overview";
import { RulesPage } from "./pages/Rules";
import { SetupPage } from "./pages/Setup";
import { TransactionsPage } from "./pages/Transactions";
import { YearPage } from "./pages/Year";

const LINKS = [
  ["/", "Overview"],
  ["/year", "Year"],
  ["/transactions", "Transactions"],
  ["/budgets", "Budgets"],
  ["/coming-up", "Coming up"],
  ["/goals", "Goals"],
  ["/net-worth", "Net worth"],
  ["/import", "Import"],
  ["/rules", "Rules"],
  ["/setup", "Accounts"],
] as const;

export function App() {
  const { pathname } = useLocation();
  // On a phone the links scroll sideways, and the current one can start out of sight.
  useEffect(() => {
    document
      .querySelector(".rail .active")
      ?.scrollIntoView({ inline: "center", block: "nearest" });
  }, [pathname]);

  return (
    <SharedProvider>
      <MonthProvider>
        <a className="skip" href="#main">
          Skip to content
        </a>
        <nav className="rail" aria-label="Pages">
          <span className="brand">
            <img src="/favicon.svg" alt="" width="28" height="28" /> Kharcha
          </span>
          {LINKS.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>
              {label}
            </NavLink>
          ))}
        </nav>
        <main id="main" tabIndex={-1}>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/year" element={<YearPage />} />
            <Route path="/transactions" element={<TransactionsPage />} />
            <Route path="/budgets" element={<BudgetsPage />} />
            <Route path="/coming-up" element={<ComingUpPage />} />
            <Route path="/goals" element={<GoalsPage />} />
            <Route path="/net-worth" element={<NetWorthPage />} />
            <Route path="/import" element={<ImportPage />} />
            <Route path="/rules" element={<RulesPage />} />
            <Route path="/setup" element={<SetupPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </MonthProvider>
    </SharedProvider>
  );
}
