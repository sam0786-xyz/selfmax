"use client";

import { useCallback, useEffect, useState } from "react";

import { Ring, Sparkline, WeekDots, lastSevenDays } from "./charts";
import { Icon, IconName } from "./ui";

// One-line summaries of each domain for the Today screen, each with its most common action.
// Shapes mirror the endpoints each tile reads; see the matching domain component for the full types.
type FinanceSummary = {
  current_balance: number;
  days_left: number;
  pending_review_count: number;
  data_updated_at: string | null;
  balance_history?: { date: string; balance: number }[]; // from CFOs that send it
};
type DayTotals = { eaten_on: string; calories_kcal: number; protein_g: number };
type Targets = { calories_kcal: number | null; protein_g: number | null };
type Split = { last_performed_on: string | null };
type Due = { product_id: string };
type RoutineToday = { routine: "morning" | "evening"; due: Due[]; log: unknown | null; last_7?: boolean[] };
type WorkoutDay = { performed_on: string };
type SkinToday = { date: string; morning: RoutineToday; evening: RoutineToday };
type Observation = { observed_on: string; overall: number };

export type Tab = "today" | "body" | "meals" | "skin" | "money";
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
  children,
}: {
  tab: Tab;
  icon: IconName;
  title: string;
  value: React.ReactNode;
  sub: React.ReactNode;
  text?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className="tile" data-area={tab}>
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
      </div>
    </section>
  );
}

function FinanceTile({ finance }: { finance: FinanceTileData }) {
  if (finance.state === "loading") return <Tile tab="money" icon="finance" title="Finance" value={loading} sub="Balance" />;
  if (finance.state === "unavailable") return <Tile tab="money" icon="finance" title="Finance" value="—" sub={unavailable} />;
  const { summary } = finance;
  const synced = summary.data_updated_at
    ? new Date(summary.data_updated_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })
    : null;
  return (
    <Tile
      tab="money"
      icon="finance"
      title="Finance"
      value={inr.format(summary.current_balance)}
      sub={`${summary.days_left} days left${synced ? ` · synced ${synced}` : ""}`}
    >
      {(summary.balance_history?.length ?? 0) > 1 && <Sparkline values={summary.balance_history!.map((d) => d.balance)} />}
    </Tile>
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
  const kcal = today?.calories_kcal ?? 0;
  const protein = today?.protein_g ?? 0;
  const left = targets.calories_kcal ? Math.max(targets.calories_kcal - kcal, 0) : null;
  return (
    <Tile
      tab="meals"
      icon="meals"
      title="Meals"
      value={
        <span className="rings">
          <Ring value={kcal} target={targets.calories_kcal} label="kcal" />
          <Ring value={protein} target={targets.protein_g} label="protein" />
        </span>
      }
      sub={
        today
          ? `${round(kcal)} kcal${left !== null ? ` · ${round(left)} left` : ""} · ${round(protein)} g protein`
          : "Nothing logged yet today"
      }
    >
      {action}
    </Tile>
  );
}

function BodyTile() {
  const [data] = useLoad<[Record<string, Split>, WorkoutDay[]]>(["/v1/body/splits", "/v1/body/workouts?limit=14"]);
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
  const trainedOn = new Set(data[1].map((w) => w.performed_on));
  const week = lastSevenDays().map(({ date, day }) => ({ day, on: trainedOn.has(date) }));
  return (
    <Tile tab="body" icon="body" title="Body" value={label} sub={`Last workout · ${daysAgo(split.last_performed_on as string)}`} text>
      <WeekDots days={week} label="Trained" />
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

  const letters = lastSevenDays();
  const dots = today.morning.last_7 && today.evening.last_7 && (
    <span className="dots-rows">
      {[today.morning, today.evening].map((routine) => (
        <span key={routine.routine} className="dots-row">
          {routine.routine === "morning" ? "AM" : "PM"}
          <WeekDots days={letters.map(({ day }, i) => ({ day, on: routine.last_7![i] }))} label={`${name(routine)} routine done`} />
        </span>
      ))}
    </span>
  );

  if (!next) {
    const any = today.morning.due.length + today.evening.due.length > 0 || today.morning.log || today.evening.log;
    return (
      <Tile tab="skin" icon="skin" title="Skin" value={any ? "Routines done" : "No routine yet"} sub={any ? sub : "Set up on the Skin tab"} text>
        {any ? dots : null}
      </Tile>
    );
  }
  return (
    <Tile tab="skin" icon="skin" title="Skin" value={`${name(next)} routine`} sub={`${next.due.length} steps · ${sub}`} text>
      {dots}
      <button type="button" className="secondary" disabled={saving} onClick={() => done(next)}>
        {saving ? "Saving…" : error ? "Try again" : "Done"}
      </button>
    </Tile>
  );
}
