"use client";

import { useCallback, useEffect, useState } from "react";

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

export function TodayCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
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

  if (data.state === "loading") return null;

  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Today</h2>
        <p className="muted">The daily overview is unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { recommendations, agents } = data.today;
  const down = agents.filter((agent) => agent.status !== "ok").map((agent) => AGENT_NAMES[agent.domain] ?? agent.domain);

  return (
    <section className="card">
      <h2>Today</h2>
      {recommendations.length === 0 && <p className="muted">Nothing needs your attention.</p>}
      {recommendations.map((recommendation) => (
        <div key={recommendation.id} className={`rec${recommendation.priority === "high" ? " high" : ""}`}>
          <span className="label">{AGENT_NAMES[recommendation.agent] ?? recommendation.agent}</span>
          <strong>{recommendation.title}</strong>
          <p className="small">{recommendation.summary}</p>
          <details>
            <summary className="small">Why</summary>
            <p className="muted small">{recommendation.rationale}</p>
            <ul className="muted small">
              {recommendation.evidence.map((item, index) => (
                <li key={index}>{item.description}</li>
              ))}
            </ul>
          </details>
          <div className="actions">
            <button type="button" onClick={() => decide(recommendation, "approve")}>
              Done
            </button>
            <button type="button" className="secondary" onClick={() => decide(recommendation, "snooze")}>
              Tomorrow
            </button>
            <button type="button" className="secondary" onClick={() => decide(recommendation, "dismiss")}>
              Dismiss
            </button>
          </div>
        </div>
      ))}
      {error && <p className="error">{error}</p>}
      {down.length > 0 && <p className="muted small">Not checked: {down.join(", ")} unavailable right now.</p>}
    </section>
  );
}
