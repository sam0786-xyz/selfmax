"use client";

import { useState } from "react";
import { CatalogueEntry, DayPlan, exerciseKey, ExerciseProgress, LiftSettings, Split, TrainingProfile, WeeklySets, Workout } from "./workouts";
import { loadDraft } from "./workout-form";
import { Icon } from "./ui";

export type Training = {
  plan: DayPlan;
  workouts: Workout[];
  drafts: Workout[];
  catalogue: CatalogueEntry[];
  progress: ExerciseProgress[];
  splits: Record<string, Split>;
  profile: TrainingProfile;
  weekly: WeeklySets;
};

export const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function shortPlan(plan: DayPlan, minutes: number): DayPlan {
  // Keep the first lift of each muscle, then use the remaining time in plan order.
  const priority = plan.body_parts.map((part) => plan.exercises.find((e) => e.body_part === part));
  let seconds = 0;
  const selected = new Set<string>();
  for (const exercise of [...priority, ...plan.exercises]) {
    if (!exercise || selected.has(exercise.name)) continue;
    if (seconds + exercise.seconds > minutes * 60 && selected.size) continue;
    selected.add(exercise.name);
    seconds += exercise.seconds;
  }
  const exercises = plan.exercises.filter((e) => selected.has(e.name));
  return { ...plan, exercises, minutes: Math.ceil(seconds / 60), short: exercises.length < plan.exercises.length };
}

export function preferredPlan(data: Training) {
  return data.plan.minutes > data.profile.minutes ? shortPlan(data.plan, data.profile.minutes) : data.plan;
}

export function WorkoutHero({ plan, start }: { plan?: DayPlan; start?: () => void }) {
  const [draft] = useState(loadDraft);
  const resume = !!draft;
  if (!plan && !resume) return null;
  const title = draft?.planned?.label ?? (draft ? draft.parts.map((p) => p[0].toUpperCase() + p.slice(1)).join(" + ") : plan?.label);
  const completed = draft?.entries.flatMap((e) => e.sets).filter((s) => s.kg && Number(s.reps) > 0).length;
  const ready = plan && !plan.done && !plan.rest && plan.exercises.length > 0;
  return (
    <section className="workout-hero">
      <div className="row small">
        <Icon name="body" />
        {resume ? "Workout in progress" : plan?.done ? "Workout logged" : plan?.short ? "Today’s short workout" : "Today’s workout"}
      </div>
      <h2>{title || "Your workout"}</h2>
      <p className="small">
        {resume
          ? `${completed} sets logged`
          : plan?.rest
            ? "Rest and recover"
            : plan?.done
              ? "Open history for your results"
              : `${plan?.exercises.length} exercises · ${plan?.exercises.reduce((n, e) => n + e.sets.length, 0)} sets · ${plan?.minutes} min`}
      </p>
      <div className="row">
        {start && ready ? (
          <button type="button" onClick={start}>
            Start workout
          </button>
        ) : (
          <a
            className="start-link"
            href={resume ? "#body" : plan?.done ? "#body/history" : ready ? "#body/start" : plan?.rest ? "#body/measurements" : "#body/settings"}
          >
            {resume ? "Resume workout" : plan?.done ? "View history" : ready ? "Start workout" : plan?.rest ? "Body check-in" : "Edit preferences"}
          </a>
        )}
        {!start && !resume && ready && <a href="#body">View plan</a>}
      </div>
    </section>
  );
}

export function TrainingWeek({ data }: { data: Training }) {
  const now = new Date(data.plan.date + "T00:00:00");
  const offset = (now.getDay() + 6) % 7;
  const dates = weekdays.map((name, i) => {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() - offset + i);
    const iso = new Date(day.getTime() - day.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const sessions = data.workouts.filter((w) => w.performed_on === iso);
    const done = sessions.length > 0;
    const partial = done && sessions.every((w) => w.session.planned_sets > w.exercises.reduce((n, e) => n + e.sets.length, 0));
    const scheduled = data.profile.days.includes(i);
    return {
      name,
      day,
      iso,
      done,
      scheduled,
      state: partial ? "Part" : done ? "Done" : !scheduled ? "Rest" : i < offset ? "Missed" : i === offset ? "Today" : "Plan",
    };
  });
  return (
    <section className="card week-panel">
      <div className="section-head">
        <h2>Training this week</h2>
        <span className="count">
          {dates.filter((d) => d.scheduled && d.done).length} of {data.profile.days.length} days
        </span>
      </div>
      <div className="training-week">
        {dates.map(({ day, name, iso, done, state }, i) =>
          done ? (
            <a
              key={iso}
              className="logged"
              aria-current={i === offset ? "date" : undefined}
              aria-label={`Review ${state === "Part" ? "partial " : ""}workout on ${iso}`}
              href={`#body/history/${iso}`}
            >
              {name}
              <span>
                <Icon name="check" />
              </span>
              {state}
            </a>
          ) : (
            <div key={iso} aria-current={i === offset ? "date" : undefined}>
              {name}
              <span>{day.getDate()}</span>
              {state}
            </div>
          ),
        )}
      </div>
      <div className="section-head">
        <span className="small muted">{data.profile.goal}</span>
        <a className="text-link" href="#body/progress">
          See progress ›
        </a>
      </div>
    </section>
  );
}

export function ProfileEditor({ data, refresh }: { data: Training; refresh: () => void }) {
  const [profile, setProfile] = useState(data.profile);
  const [name, setName] = useState(data.plan.exercises[0]?.name ?? data.catalogue[0].name);
  const [message, setMessage] = useState("");
  const key = exerciseKey(name);
  const selected: LiftSettings = profile.lifts[key] ?? {
    step: key.includes("assisted") ? 5 : 2.5,
    low: profile.goal === "Strength" ? 5 : 8,
    high: profile.goal === "Strength" ? 8 : 12,
    rest: data.catalogue.find((e) => e.name === name)?.rest_seconds || 120,
    setup: "",
    per_hand: false,
    preference: "normal",
  };
  function lift(update: Partial<LiftSettings>) {
    setProfile({ ...profile, lifts: { ...profile.lifts, [key]: { ...selected, ...update } } });
    setMessage("");
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    setMessage("Saving…");
    const res = await fetch("/v1/body/training/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(profile),
    }).catch(() => null);
    setMessage(res?.ok ? "Plan updated" : "Could not save. Check the rep ranges and your connection.");
    if (res?.ok) refresh();
  }
  const names = [...new Set([...data.progress.map((p) => p.name), ...data.catalogue.filter((e) => e.kind === "strength").map((e) => e.name)])];
  return (
    <form className="card" onSubmit={save}>
      <h2>Training preferences</h2>
      <label>
        Goal
        <select value={profile.goal} onChange={(e) => setProfile({ ...profile, goal: e.target.value })}>
          {["Muscle growth", "Strength", "Consistency"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </label>
      <label>
        Experience
        <select value={profile.experience} onChange={(e) => setProfile({ ...profile, experience: e.target.value })}>
          {["New", "Regular", "Experienced"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </label>
      <p className="small muted">
        Strength defaults to 5–8 reps. Other goals use 8–12. New lifters and consistency plans start with two sets per new exercise. Saved exercise
        settings take priority.
      </p>
      <label>
        Minutes available
        <input
          type="number"
          min="15"
          max="180"
          required
          value={profile.minutes}
          onChange={(e) => setProfile({ ...profile, minutes: Number(e.target.value) })}
        />
      </label>
      <div className="chips">
        {weekdays.map((day, i) => {
          const on = profile.days.includes(i);
          return (
            <button
              key={day}
              type="button"
              className={`chip ${on ? "on" : ""}`}
              aria-pressed={on}
              onClick={() => setProfile({ ...profile, days: on ? profile.days.filter((d) => d !== i) : [...profile.days, i] })}
            >
              {day}
            </button>
          );
        })}
      </div>
      <h3>Equipment & exercise memory</h3>
      <select aria-label="Edit exercise settings" value={name} onChange={(e) => setName(e.target.value)}>
        {names.map((v) => (
          <option key={v}>{v}</option>
        ))}
      </select>
      <select
        aria-label="Preference"
        value={selected.preference}
        onChange={(e) => lift({ preference: e.target.value as LiftSettings["preference"] })}
      >
        <option value="normal">Use recent exercises</option>
        <option value="prefer">Prefer in its movement slot</option>
        <option value="exclude">Exclude from plans</option>
      </select>
      <div className="pair">
        {(
          [
            ["step", "Step (kg)", 0.1, 100],
            ["rest", "Rest (s)", 15, 600],
            ["low", "Min reps", 1, 100],
            ["high", "Max reps", 1, 100],
          ] as const
        ).map(([field, label, min, max]) => (
          <label key={field}>
            {label}
            <input
              type="number"
              min={min}
              max={max}
              required
              step={field === "step" ? "any" : 1}
              value={selected[field] || ""}
              onChange={(e) => lift({ [field]: Number(e.target.value) })}
            />
          </label>
        ))}
      </div>
      <label className="check">
        <input type="checkbox" checked={selected.per_hand} onChange={() => lift({ per_hand: !selected.per_hand })} />
        Record kg per hand
      </label>
      <input
        aria-label="Setup notes"
        maxLength={200}
        placeholder="Seat, grip or setup notes"
        value={selected.setup}
        onChange={(e) => lift({ setup: e.target.value })}
      />
      <button disabled={!profile.days.length || message === "Saving…"}>Save preferences</button>
      <p role="status" className="small">
        {message}
      </p>
    </form>
  );
}
