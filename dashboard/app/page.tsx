"use client";

import { useCallback, useEffect, useState } from "react";

import { BodyCard } from "./body";
import { CheckInCard } from "./checkins";
import { CardAlerts, CreditCards, Income, InvestmentsCard, ParentsMoneyCard } from "./finance";
import { GrowthCard } from "./growth";
import { MealsCard } from "./meals";
import { SkinCard } from "./skin";
import { SkinCheckInCard } from "./skin-checkin";
import { Tab, Tiles } from "./tiles";
import { UpNext } from "./today";
import { Icon, IconName, Skeleton } from "./ui";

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
  card?: CardAlerts | null;
  cards?: CardAlerts[];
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

const TABS: { tab: Tab; label: string; icon: IconName }[] = [
  { tab: "today", label: "Today", icon: "today" },
  { tab: "body", label: "Body", icon: "body" },
  { tab: "meals", label: "Meals", icon: "meals" },
  { tab: "skin", label: "Skin", icon: "skin" },
  { tab: "money", label: "Money", icon: "finance" },
];

// The tab lives in the URL hash (#body, #skin, ...), so the back gesture and reloads keep your place.
function tabFromHash(): Tab {
  const raw = window.location.hash.slice(1);
  const hash = raw === "more" ? "money" : raw; // the old name of the Money tab, from saved links
  return TABS.find((t) => t.tab === hash)?.tab ?? "today";
}

// Remembers only that this browser signed in before (never the token), so the app can show its tabs
// at once instead of waiting for the finance summary, which waits for the CFO. A 401 clears it.
const SIGNED_IN = "selfmax.signed-in";

export default function Home() {
  const [finance, setFinance] = useState<Finance>({ state: "loading" });
  const [signedInBefore, setSignedInBefore] = useState(false);
  const [tab, setTab] = useState<Tab>("today");
  const [date, setDate] = useState("");
  const refresh = useCallback(
    () =>
      loadFinance().then((result) => {
        if (result.state === "signed-out") localStorage.removeItem(SIGNED_IN);
        else localStorage.setItem(SIGNED_IN, "1");
        setFinance(result);
      }),
    [],
  );

  useEffect(() => {
    setSignedInBefore(localStorage.getItem(SIGNED_IN) === "1");
    refresh();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  }, [refresh]);

  useEffect(() => {
    const sync = () => {
      setTab(tabFromHash());
      setDate(new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }));
      window.scrollTo(0, 0);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  const signedIn = finance.state === "ready" || finance.state === "unavailable" || (finance.state === "loading" && signedInBefore);
  const title = signedIn ? TABS.find((t) => t.tab === tab)?.label : "SELFMAX";

  return (
    <div className="app">
      <header className="app-header">
        <span className="date">{date || "\u00a0"}</span>
        <h1>{title}</h1>
      </header>
      <main className="screen" data-area={tab === "today" ? undefined : tab}>
        {finance.state === "loading" && !signedInBefore && (
          <>
            <Skeleton lines={4} />
            <Skeleton />
          </>
        )}
        {finance.state === "signed-out" && <SignIn onSignedIn={refresh} />}
        {signedIn && tab === "today" && (
          <>
            <UpNext />
            <Tiles finance={finance.state === "ready" || finance.state === "loading" ? finance : { state: "unavailable" }} />
            <GrowthCard />
          </>
        )}
        {signedIn && tab === "body" && (
          <>
            <BodyCard />
            <CheckInCard />
          </>
        )}
        {signedIn && tab === "meals" && <MealsCard />}
        {signedIn && tab === "skin" && (
          <>
            <SkinCard />
            <SkinCheckInCard />
          </>
        )}
        {signedIn && tab === "money" && (
          <>
            {finance.state === "loading" ? <Skeleton lines={4} /> : <FinanceCard finance={finance} />}
            <ParentsMoneyCard />
            <InvestmentsCard />
          </>
        )}
      </main>
      {signedIn && (
        <nav className="tabbar" aria-label="Sections">
          {TABS.map((t) => (
            <a key={t.tab} href={`#${t.tab}`} data-area={t.tab === "today" ? undefined : t.tab} aria-current={tab === t.tab ? "page" : undefined}>
              <Icon name={t.icon} size={22} />
              {t.label}
            </a>
          ))}
        </nav>
      )}
    </div>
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
        <Income spent={null} />
        <CreditCards alerts={[]} />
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
          Spending in {new Date(`${summary.month}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long" })}: {inr.format(total)}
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
      <Income spent={total} />
      <CreditCards alerts={summary.cards?.length ? summary.cards : summary.card ? [summary.card] : []} />
      {!summary.spending_complete && (
        <p className="muted small">The CFO no longer holds every transaction from this month, so totals may be low.</p>
      )}
      <p className="muted small">
        Updated{" "}
        {summary.data_updated_at
          ? new Date(summary.data_updated_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
          : "unknown"}
      </p>
    </section>
  );
}
