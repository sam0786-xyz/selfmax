"use client";

import { useCallback, useEffect, useState } from "react";

import { Assistant } from "./assistant";
import { BodyCard } from "./body";
import { Money, FinanceSummary } from "./money";
import { GrowthCard } from "./growth";
import { MealsCard } from "./meals";
import { SkinCard } from "./skin";
import { SkinCheckInCard } from "./skin-checkin";
import { Tab, Tiles, Settings } from "./tiles";

import { Icon, IconName, Skeleton } from "./ui";

type Finance =
  { state: "loading" } | { state: "signed-out" } | { state: "ready"; summary: FinanceSummary } | { state: "unavailable"; requestId?: string };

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
  const raw = window.location.hash.slice(1).split("/")[0];
  const hash = raw === "more" ? "money" : raw; // the old name of the Money tab, from saved links
  return hash === "growth" || hash === "review" || hash === "settings" ? hash : (TABS.find((t) => t.tab === hash)?.tab ?? "today");
}

// A previously signed-in device can reopen its local workout offline. Never store the access token here.
const SIGNED_IN = "selfmax.signed-in";

export default function Home() {
  const [version, setVersion] = useState(0);
  const [finance, setFinance] = useState<Finance>({ state: "loading" });
  const [signedInBefore, setSignedInBefore] = useState(false);
  const [tab, setTab] = useState<Tab>("today");
  const [route, setRoute] = useState("");
  const [date, setDate] = useState("");
  const refresh = useCallback(async () => {
    const response = await fetch("/auth/session", { cache: "no-store" }).catch(() => null);
    if (response?.status === 401) {
      localStorage.removeItem(SIGNED_IN);
      setSignedInBefore(false);
      setFinance({ state: "signed-out" });
      return;
    }
    if (!response?.ok) {
      setSignedInBefore(!response && localStorage.getItem(SIGNED_IN) === "1");
      setFinance({ state: "unavailable" });
      return;
    }
    localStorage.setItem(SIGNED_IN, "1");
    setSignedInBefore(true);
    setFinance({ state: "loading" });
    setFinance(await loadFinance());
  }, []);

  useEffect(() => {
    const syncSignOut = (event: StorageEvent) => {
      if (event.key === SIGNED_IN && !event.newValue) location.reload();
    };
    window.addEventListener("storage", syncSignOut);
    setSignedInBefore(localStorage.getItem(SIGNED_IN) === "1"); // show the tabs at once; a 401 takes them away
    refresh();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
    return () => window.removeEventListener("storage", syncSignOut);
  }, [refresh]);

  useEffect(() => {
    const sync = () => {
      setTab(tabFromHash());
      setRoute(window.location.hash.split("/").slice(1).join("/"));
      setDate(new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }));
      window.scrollTo(0, 0);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  const signedIn = signedInBefore && finance.state !== "signed-out";
  const hour = new Date().getHours();
  const title =
    tab === "today"
      ? `Good ${hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"}`
      : tab === "review"
        ? "Weekly review"
        : tab[0].toUpperCase() + tab.slice(1);
  const nav = signedIn && (
    <nav className="tabbar" aria-label="Sections">
      {TABS.map((t) => (
        <a key={t.tab} href={`#${t.tab}`} data-area={t.tab} aria-current={tab === t.tab ? "page" : undefined}>
          <Icon name={t.icon} size={22} />
          {t.label}
        </a>
      ))}
    </nav>
  );

  return (
    <div className="app">
      <header className="app-header">
        <a href="#today" className="brand">
          <svg width="32" height="28" viewBox="0 0 36 32" aria-hidden="true">
            <path fill="currentColor" d="M0 27 11 5h8L8 27zM12 27 23 5h8L20 27zM24 27l6-12 6 12z" />
          </svg>{" "}
          SELFMAX
        </a>
        {nav}
        {signedIn && (
          <a className="text-link" href="#settings">
            Settings
          </a>
        )}
      </header>
      {signedIn && (
        <div className="page-heading section-head">
          <div>
            <span className="muted small">{date}</span>
            <h1>{title}</h1>
          </div>
          {tab === "today" ? (
            <a className="review-link" href="#review" aria-label="Weekly review">
              <Icon name="today" />
              <span>Weekly review</span>
            </a>
          ) : (
            <a href="#today" className="text-link">
              ‹ Today
            </a>
          )}
        </div>
      )}
      <main className="screen" data-area={tab === "today" ? undefined : tab}>
        {finance.state === "loading" && !signedInBefore && (
          <>
            <Skeleton lines={4} />
            <Skeleton />
          </>
        )}
        {finance.state === "unavailable" && !signedInBefore && (
          <div className="notice">
            Couldn’t verify your session.{" "}
            <button className="secondary" onClick={refresh}>
              Retry
            </button>
          </div>
        )}
        {finance.state === "signed-out" && <SignIn onSignedIn={refresh} />}
        {signedIn && tab === "today" && <Assistant changed={() => { setVersion(v=>v+1); refresh(); }} />}
        {signedIn && (tab === "today" || tab === "review") && (
          <Tiles key={version} review={tab === "review"} finance={finance.state === "ready" || finance.state === "loading" ? finance : { state: "unavailable" }} />
        )}
        {signedIn && tab === "growth" && <GrowthCard />}
        {signedIn && tab === "settings" && <Settings />}
        {signedIn && tab === "body" && <BodyCard route={route} />}
        {signedIn && tab === "meals" && <MealsCard />}
        {signedIn && tab === "skin" && (
          <>
            <SkinCard />
            <SkinCheckInCard />
          </>
        )}
        {signedIn && tab === "money" && (
          <Money route={route} summary={finance.state === "ready" ? finance.summary : null}
            loading={finance.state === "loading"} refresh={refresh} />
        )}
      </main>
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
      localStorage.setItem(SIGNED_IN, "1");
      setToken("");
      onSignedIn();
    } else {
      setError(response.status === 401 ? "That access token is not valid." : "Sign-in is unavailable right now.");
    }
  }

  return (
    <form className="card" onSubmit={submit}>
      <label htmlFor="token">Access token</label>
      <input id="token" type="password" autoComplete="current-password" value={token} onChange={(event) => setToken(event.target.value)} required />
      <button type="submit">Sign in</button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
