"use client";

import { useCallback, useEffect, useState } from "react";

import { Icon, IconName } from "./ui";

// One-line summaries of each domain for the Today screen, each with its most common action.
// Shapes mirror the endpoints each tile reads; see the matching domain component for the full types.
type FinanceSummary = { current_balance: number; days_left: number; pending_review_count: number; data_updated_at: string | null };
type DayTotals = { eaten_on: string; calories_kcal: number; protein_g: number };
type Targets = { calories_kcal: number | null; protein_g: number | null };
type Split = { last_performed_on: string | null };
type Due = { product_id: string };
type RoutineToday = { routine: "morning" | "evening"; due: Due[]; log: unknown | null };
type SkinToday = { date: string; morning: RoutineToday; evening: RoutineToday };
type Observation = { observed_on: string; overall: number };
type Week = { priorities: { done: boolean }[] };

export type Tab = "today" | "body" | "meals" | "skin" | "more";
export type FinanceTileData = { state: "ready"; summary: FinanceSummary } | { state: "loading" } | { state: "unavailable" };

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const round = (n: number) => Math.round(n).toLocaleString("en-IN");

export function localDate(date = new Date()): string {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function daysAgo(iso: string): string {
  const days = Math.round((new Date(`${localDate()}T00:00:00`).getTime() - new Date(`${iso}T00:00:00`).getTime()) / 86400000);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
}

// Loads several endpoints together; null while loading, "error" if any fails.
function useLoad<T extends unknown[]>(urls: string[]): [T | null | "error", () => Promise<void>] {
  const [data, setData] = useState<T | null | "error">(null);
  const key = urls.join(" ");
  const load = useCallback(async () => {
    try {
      const responses = await Promise.all(key.split(" ").map((url) => fetch(url, { credentials: "same-origin" })));
      if (responses.some((response) => !response.ok)) return setData("error");
      setData((await Promise.all(responses.map((response) => response.json()))) as T);
    } catch {
      setData("error");
    }
  }, [key]);
  useEffect(() => {
    load();
  }, [load]);
  return [data, load];
}

function Tile({
  tab,
  icon,
  title,
  value,
  sub,
  text = false,
  wide = false,
  children,
}: {
  tab: Tab;
  icon: IconName;
  title: string;
  value: React.ReactNode;
  sub: React.ReactNode;
  text?: boolean;
  wide?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className={`tile${wide ? " wide" : ""}`}>
      <a href={`#${tab}`} className="tile-link">
        <span className="tile-head">
          <Icon name={icon} /> {title} <Icon name="chevron" size={18} />
        </span>
        <span className="stack">
          <span className={`tile-value${text ? " text" : ""}`}>{value}</span>
          <span className="tile-sub">{sub}</span>
        </span>
      </a>
      {children}
    </div>
  );
}

const loading = <span className="muted">…</span>;
const unavailable = "Unavailable right now";

export function Tiles({ finance }: { finance: FinanceTileData }) {
  return (
    <section className="stack">
      <h2>Areas</h2>
      <div className="tiles">
        <FinanceTile finance={finance} />
        <MealsTile />
        <BodyTile />
        <SkinTile />
        <GrowthTile />
      </div>
    </section>
  );
}

function FinanceTile({ finance }: { finance: FinanceTileData }) {
  if (finance.state === "loading") return <Tile tab="more" icon="finance" title="Finance" value={loading} sub="Balance" />;
  if (finance.state === "unavailable") return <Tile tab="more" icon="finance" title="Finance" value="—" sub={unavailable} />;
  const { summary } = finance;
  const synced = summary.data_updated_at
    ? new Date(summary.data_updated_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })
    : null;
  return (
    <Tile
      tab="more"
      icon="finance"
      title="Finance"
      value={inr.format(summary.current_balance)}
      sub={`${summary.days_left} days left${synced ? ` · synced ${synced}` : ""}`}
    />
  );
}

function MealsTile() {
  const [data] = useLoad<[DayTotals[], Targets]>(["/v1/body/meals/days", "/v1/body/targets"]);
  const action = (
    <a href="#meals" className="button-link">
      <Icon name="plus" size={18} /> Log meal
    </a>
  );
  if (data === null) return <Tile tab="meals" icon="meals" title="Meals" value={loading} sub="Today" />;
  if (data === "error") return <Tile tab="meals" icon="meals" title="Meals" value="—" sub={unavailable} />;
  const [days, targets] = data;
  const today = days.find((day) => day.eaten_on === localDate());
  const kcal = targets.calories_kcal ? `of ${round(targets.calories_kcal)}` : "today";
  return (
    <Tile
      tab="meals"
      icon="meals"
      title="Meals"
      value={`${today ? round(today.calories_kcal) : "0"} kcal`}
      sub={`${kcal} · ${today ? `${round(today.protein_g)} g protein` : "nothing logged"}`}
    >
      {action}
    </Tile>
  );
}

function BodyTile() {
  const [data] = useLoad<[Record<string, Split>]>(["/v1/body/splits"]);
  const action = (
    <a href="#body" className="button-link">
      <Icon name="plus" size={18} /> Log workout
    </a>
  );
  if (data === null) return <Tile tab="body" icon="body" title="Body" value={loading} sub="Last workout" text />;
  if (data === "error") return <Tile tab="body" icon="body" title="Body" value="—" sub={unavailable} text />;
  const trained = Object.entries(data[0])
    .filter(([, split]) => split.last_performed_on)
    .sort(([, a], [, b]) => (b.last_performed_on as string).localeCompare(a.last_performed_on as string));
  if (trained.length === 0) {
    return (
      <Tile tab="body" icon="body" title="Body" value="No workouts yet" sub="Log your first one" text>
        {action}
      </Tile>
    );
  }
  const [label, split] = trained[0];
  return (
    <Tile tab="body" icon="body" title="Body" value={label} sub={`Last workout · ${daysAgo(split.last_performed_on as string)}`} text>
      {action}
    </Tile>
  );
}

function SkinTile() {
  const [data, reload] = useLoad<[SkinToday, Observation[]]>(["/v1/skin/today", "/v1/skin/observations"]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  if (data === null) return <Tile tab="skin" icon="skin" title="Skin" value={loading} sub="Routine" text />;
  if (data === "error") return <Tile tab="skin" icon="skin" title="Skin" value="—" sub={unavailable} text />;

  const [today, observations] = data;
  const order = new Date().getHours() < 15 ? [today.morning, today.evening] : [today.evening, today.morning];
  const next = order.find((routine) => routine.due.length > 0 && !routine.log);
  const checkIn = observations.find((o) => o.observed_on === today.date);
  const sub = checkIn ? `Checked in · ${checkIn.overall}/5` : "Check-in pending";
  const name = (routine: RoutineToday) => (routine.routine === "morning" ? "Morning" : "Evening");

  // One tap logs every due step as used; skipping individual steps happens on the Skin screen.
  async function done(routine: RoutineToday) {
    setSaving(true);
    setError(false);
    const response = await fetch(`/v1/skin/logs/${today.date}/${routine.routine}`, {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ used: routine.due.map((step) => step.product_id), skipped: [] }),
    }).catch(() => null);
    setError(!response?.ok);
    await reload();
    setSaving(false);
  }

  if (!next) {
    const any = today.morning.due.length + today.evening.due.length > 0 || today.morning.log || today.evening.log;
    return <Tile tab="skin" icon="skin" title="Skin" value={any ? "Routines done" : "No routine yet"} sub={any ? sub : "Set up on the Skin tab"} text />;
  }
  return (
    <Tile tab="skin" icon="skin" title="Skin" value={`${name(next)} routine`} sub={`${next.due.length} steps · ${sub}`} text>
      <button type="button" className="secondary" disabled={saving} onClick={() => done(next)}>
        {saving ? "Saving…" : error ? "Try again" : "Done"}
      </button>
    </Tile>
  );
}

function GrowthTile() {
  const [data] = useLoad<[Week]>(["/v1/growth/weeks/current"]);
  let sub: React.ReactNode = loading;
  if (data === "error") sub = unavailable;
  else if (data !== null) {
    const priorities = data[0].priorities;
    sub = priorities.length === 0 ? "No priorities picked this week" : `${priorities.filter((p) => p.done).length} of ${priorities.length} weekly priorities done`;
  }
  return (
    <div className="tile wide">
      <a href="#more" className="tile-link row-link">
        <span className="tile-badge">
          <Icon name="growth" size={22} />
        </span>
        <span className="stack">
          <span className="tile-head">Growth</span>
          <span className="tile-sub">{sub}</span>
        </span>
        <Icon name="chevron" size={18} />
      </a>
    </div>
  );
}
