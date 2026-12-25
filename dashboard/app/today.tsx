"use client";

import { useCallback, useEffect, useState } from "react";

import { Icon, Skeleton } from "./ui";

// Mirror Today, Recommendation and Health in app/today.py and app/platform/schemas.py.
type Recommendation = {
  id: string;
  agent: string;
  title: string;
  summary: string;
  rationale: string;
  evidence: { source: string; description: string }[];
  priority: "low" | "normal" | "high";
};
type Health = { domain: string; status: "ok" | "degraded" | "down" };
type Today = { date: string; recommendations: Recommendation[]; agents: Health[] };

type Data = { state: "loading" } | { state: "ready"; today: Today } | { state: "unavailable"; requestId?: string };

const AGENT_NAMES: Record<string, string> = { finance: "Finance", body: "Body", skin: "Skin", growth: "Growth" };
const RANK = { high: 0, normal: 1, low: 2 };
const SHOWN = 3; // the rest are grouped by area, one area open at a time

async function loadToday(): Promise<Data> {
  try {
    const response = await fetch("/v1/today", { credentials: "same-origin" });
    if (response.ok) return { state: "ready", today: await response.json() };
    const error = await response.json().catch(() => ({}));
    return { state: "unavailable", requestId: error.request_id };
  } catch {
    return { state: "unavailable" };
  }
}

function tomorrowMorning(): string {
  const next = new Date();
  next.setDate(next.getDate() + 1);
  next.setHours(8, 0, 0, 0);
  return next.toISOString();
}

const nameList = (names: string[]) => (names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

export function UpNext() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [area, setArea] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState("");
  const refresh = useCallback(() => loadToday().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function decide(recommendation: Recommendation, decision: "approve" | "dismiss" | "snooze") {
    setError("");
    const body = decision === "snooze" ? { decision, snooze_until: tomorrowMorning() } : { decision };
    const response = await fetch(`/v1/recommendations/${recommendation.id}/decision`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).catch(() => null);
    if (!response?.ok) setError("Could not save that. Try again.");
    refresh();
  }

  async function retry() {
    setRetrying(true);
    await refresh();
    setRetrying(false);
  }

  if (data.state === "loading") {
    return (
      <section className="stack">
        <div className="section-head">
          <h2>Up next</h2>
        </div>
        <Skeleton lines={4} />
      </section>
    );
  }

  if (data.state === "unavailable") {
    return (
      <section className="stack">
        <h2>Up next</h2>
        <div className="notice">
          <span className="small">
            <Icon name="offline" size={18} /> The daily overview couldn&apos;t load.
          </span>
          <button type="button" className="secondary" disabled={retrying} onClick={retry}>
            {retrying ? "Checking…" : "Retry"}
          </button>
        </div>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const recommendations = [...data.today.recommendations].sort((a, b) => RANK[a.priority] - RANK[b.priority]);
  const shown = recommendations.slice(0, SHOWN);
  const groups = new Map<string, Recommendation[]>();
  recommendations.slice(SHOWN).forEach((r) => groups.set(r.agent, [...(groups.get(r.agent) ?? []), r]));
  const areas = [...groups.entries()].sort(([, a], [, b]) => b.length - a.length);
  const opened = area ? groups.get(area) : undefined;
  const down = data.today.agents.filter((agent) => agent.status !== "ok").map((agent) => AGENT_NAMES[agent.domain] ?? agent.domain);

  return (
    <section className="stack">
      <div className="section-head">
        <h2>Up next</h2>
        {recommendations.length > 0 && <span className="count">{recommendations.length}</span>}
      </div>
      {recommendations.length === 0 && (
        <p className="empty card">
          <Icon name="check" /> Nothing needs your attention.
        </p>
      )}
      {shown.length > 0 && <Suggestion recommendation={shown[0]} decide={decide} focus />}
      {shown.length > 1 && (
        <div className="card list">
          {shown.slice(1).map((recommendation) => (
            <Suggestion key={recommendation.id} recommendation={recommendation} decide={decide} />
          ))}
        </div>
      )}
      {areas.length > 0 && (
        <div className="stack">
          <span className="label">More by area</span>
          <div className="chips">
            {areas.map(([agent, items]) => (
              <button
                type="button"
                key={agent}
                className={`chip${area === agent ? " on" : ""}`}
                aria-expanded={area === agent}
                onClick={() => setArea(area === agent ? null : agent)}
              >
                {AGENT_NAMES[agent] ?? agent} · {items.length}
              </button>
            ))}
          </div>
          {opened && (
            <div className="card list">
              {opened.map((recommendation) => (
                <Suggestion key={recommendation.id} recommendation={recommendation} decide={decide} />
              ))}
            </div>
          )}
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {down.length > 0 && (
        <div className="notice">
          <span className="small">
            <Icon name="offline" size={18} /> {nameList(down)} couldn&apos;t be checked.
          </span>
          <button type="button" className="secondary" disabled={retrying} onClick={retry}>
            {retrying ? "Checking…" : "Retry"}
          </button>
        </div>
      )}
    </section>
  );
}

type Decide = (recommendation: Recommendation, decision: "approve" | "dismiss" | "snooze") => void;

// The first suggestion is open with its actions; the rest are rows that open on tap.
function Suggestion({ recommendation, decide, focus = false }: { recommendation: Recommendation; decide: Decide; focus?: boolean }) {
  const meta = (
    <span className="meta">
      {AGENT_NAMES[recommendation.agent] ?? recommendation.agent}
      {recommendation.priority === "high" && <span className="urgent">Urgent</span>}
    </span>
  );
  const body = (
    <>
      <p className="small muted">{recommendation.summary}</p>
      <details className="why-toggle">
        <summary>
          <Icon name="info" size={16} /> Why
        </summary>
        <div className="why small muted">
          <p>{recommendation.rationale}</p>
          <ul>
            {recommendation.evidence.map((item, index) => (
              <li key={index}>{item.description}</li>
            ))}
          </ul>
        </div>
      </details>
      <a
        className="text-link"
        href={
          recommendation.agent === "finance"
            ? "#money"
            : recommendation.agent === "body"
              ? /protein|kcal|carbs|fat|calorie/i.test(recommendation.title)
                ? "#meals"
                : /check-in/i.test(recommendation.title)
                  ? "#body/measurements"
                  : "#body"
              : "#" + recommendation.agent
        }
      >
        Open {AGENT_NAMES[recommendation.agent]} ›
      </a>
      <div className="actions">
        <button type="button" onClick={() => decide(recommendation, "approve")}>
          Reviewed
        </button>
        <button type="button" className="secondary" onClick={() => decide(recommendation, "snooze")}>
          Tomorrow
        </button>
        <button type="button" className="text" onClick={() => decide(recommendation, "dismiss")}>
          Dismiss
        </button>
      </div>
    </>
  );
  if (focus) {
    return (
      <article className="card rec">
        {meta}
        <h3>{recommendation.title}</h3>
        {body}
      </article>
    );
  }
  return (
    <details className="rec-row">
      <summary>
        {meta}
        <span className="rec-title">{recommendation.title}</span>
      </summary>
      <div className="rec-body">{body}</div>
    </details>
  );
}
