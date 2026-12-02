"use client";

import { useCallback, useEffect, useState } from "react";

import { BodyCard } from "./body";
import { GrowthCard } from "./growth";
import { MealsCard } from "./meals";
import { SkinCard } from "./skin";
import { SkinCheckInCard } from "./skin-checkin";
import { TodayCard } from "./today";

// Mirrors FinanceSummary in app/finance/client.py (CFO contract v1).
type FinanceSummary = {
  schema_version: 1;
  current_balance: number;
  days_left: number;
  month: string;
  spending_by_category: Record<string, number>;
  spending_complete: boolean;
  pending_review_count: number;
  data_updated_at: string | null;
};

type Finance =
  | { state: "loading" }
  | { state: "signed-out" }
  | { state: "ready"; summary: FinanceSummary }
  | { state: "unavailable"; requestId?: string };

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

async function loadFinance(): Promise<Finance> {
  try {
    const response = await fetch("/v1/finance/summary", { credentials: "same-origin" });
    if (response.status === 401) return { state: "signed-out" };
    if (response.ok) return { state: "ready", summary: await response.json() };
    const error = await response.json().catch(() => ({}));
    return { state: "unavailable", requestId: error.request_id };
  } catch {
    return { state: "unavailable" };
  }
}

export default function Home() {
  const [finance, setFinance] = useState<Finance>({ state: "loading" });
  const refresh = useCallback(() => loadFinance().then(setFinance), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return (
    <main>
      <h1>SELFMAX</h1>
      {finance.state === "loading" && <p className="muted">Loading…</p>}
      {finance.state === "signed-out" && <SignIn onSignedIn={refresh} />}
      {(finance.state === "ready" || finance.state === "unavailable") && <TodayCard />}
      {(finance.state === "ready" || finance.state === "unavailable") && <FinanceCard finance={finance} />}
      {(finance.state === "ready" || finance.state === "unavailable") && <BodyCard />}
      {(finance.state === "ready" || finance.state === "unavailable") && <MealsCard />}
      {(finance.state === "ready" || finance.state === "unavailable") && <GrowthCard />}
      {(finance.state === "ready" || finance.state === "unavailable") && <SkinCard />}
      {(finance.state === "ready" || finance.state === "unavailable") && <SkinCheckInCard />}
    </main>
  );
}

function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const response = await fetch("/auth/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (response.ok) {
      setToken("");
      onSignedIn();
    } else {
      setError(response.status === 401 ? "That access token is not valid." : "Sign-in is unavailable right now.");
    }
  }

  return (
    <form className="card" onSubmit={submit}>
      <label htmlFor="token">Access token</label>
      <input
        id="token"
        type="password"
        autoComplete="current-password"
        value={token}
        onChange={(event) => setToken(event.target.value)}
        required
      />
      <button type="submit">Sign in</button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function FinanceCard({ finance }: { finance: Extract<Finance, { state: "ready" | "unavailable" }> }) {
  if (finance.state === "unavailable") {
    return (
      <section className="card">
        <h2>Finance</h2>
        <p className="muted">Finance is unavailable right now.</p>
        {finance.requestId && <p className="muted small">Request ID: {finance.requestId}</p>}
      </section>
    );
  }

  const { summary } = finance;
  const categories = Object.entries(summary.spending_by_category).sort(([, a], [, b]) => b - a);
  const total = categories.reduce((sum, [, amount]) => sum + amount, 0);

  return (
    <section className="card">
      <h2>Finance</h2>
      <div className="stats">
        <div>
          <span className="label">Balance</span>
          <span className="value">{inr.format(summary.current_balance)}</span>
        </div>
        <div>
          <span className="label">Days left</span>
          <span className="value">{summary.days_left}</span>
        </div>
        <div>
          <span className="label">To review</span>
          <span className="value">{summary.pending_review_count}</span>
        </div>
      </div>

      <details>
        <summary>
          Spending in {summary.month}: {inr.format(total)}
          {!summary.spending_complete && <span className="muted"> (partial)</span>}
        </summary>
        {categories.length === 0 ? (
          <p className="muted">No bank debits yet this month.</p>
        ) : (
          <ul className="categories">
            {categories.map(([category, amount]) => (
              <li key={category}>
                <span>{category}</span>
                <span>{inr.format(amount)}</span>
              </li>
            ))}
          </ul>
        )}
      </details>
      {!summary.spending_complete && (
        <p className="muted small">The CFO no longer holds every transaction from this month, so totals may be low.</p>
      )}
      <p className="muted small">
        Updated {summary.data_updated_at ? new Date(summary.data_updated_at).toLocaleString("en-IN") : "unknown"}
      </p>
    </section>
  );
}
