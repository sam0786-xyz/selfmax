"use client";

import { useEffect, useRef, useState } from "react";

import {
  BODY_PARTS,
  BodyPart,
  CatalogueEntry,
  DayPlan,
  errorOf,
  Exercise,
  exerciseKey,
  ExerciseProgress,
  loadHint,
  Segment,
  Split,
  splitLabel,
  today,
  Workout,
} from "./workouts";

// One exercise in the form; numbers stay as typed until saved.
type SegmentEntry = { minutes: string; speed: string; incline: string };
// target is the planned reps ("10", "8–12"), shown until you enter yours.
type SetEntry = { kg: string; reps: string; target: string };
type Entry = {
  name: string;
  cardio: boolean;
  carried: boolean; // minutes filled in from last time and not confirmed yet, so not saved by itself
  sets: SetEntry[];
  minutes: string;
  km: string;
  segments: SegmentEntry[];
};
const KG_STEP = 2.5; // matches STEP_KG in app/body/workouts.py
const blankSets = (count: number) => Array.from({ length: count }, () => ({ kg: "", reps: "", target: "" }));
const blankEntry = (): Entry => ({ name: "", cardio: false, carried: false, sets: blankSets(3), minutes: "", km: "", segments: [] });
const blankSegment = (): SegmentEntry => ({ minutes: "", speed: "", incline: "" });
// A treadmill session is logged in segments, as you change the speed and incline.
const segmented = (name: string) => name.toLowerCase().includes("treadmill");
const toSegmentEntry = (s: Segment): SegmentEntry => ({
  minutes: String(s.minutes),
  speed: s.speed_kmh === null ? "" : String(s.speed_kmh),
  incline: s.incline_pct === null ? "" : String(s.incline_pct),
});

// A planned exercise with its planned sets, the weight filled in and the reps left to enter.
function fromPlan(plan: DayPlan): Entry[] {
  return plan.exercises.map((e) => ({
    name: e.name,
    cardio: false,
    carried: false,
    sets: e.sets.map((s) => ({ kg: s.weight_kg === null ? "" : String(s.weight_kg), reps: "", target: s.reps })),
    minutes: "",
    km: "",
    segments: [],
  }));
}

// An exercise from last time: its weights with the reps left to enter, or its minutes to confirm.
function fromExercise(exercise: Exercise): Entry {
  return {
    name: exercise.name,
    cardio: exercise.minutes !== null,
    carried: exercise.minutes !== null,
    sets: exercise.sets.map((s) => ({ kg: String(s.weight_kg), reps: "", target: String(s.reps) })),
    minutes: exercise.minutes === null ? "" : String(exercise.minutes),
    km: exercise.distance_km === null ? "" : String(exercise.distance_km),
    segments: (exercise.segments ?? []).map(toSegmentEntry),
  };
}

// The workout being entered, kept on this phone until it is finished: switching tabs, a reload or a
// dead spot in the gym loses nothing. The finished sets are also saved to the server as you go.
type Draft = {
  id: string;
  original: string | null; // an earlier workout being edited, as it was, to undo the changes
  parts: BodyPart[];
  other: boolean;
  performedOn: string;
  entries: Entry[];
  planned: DayPlan | null;
  edited: boolean;
  notes: string;
  progress: ExerciseProgress[]; // as it was before this workout, so "Last:" stays last time
  touchedAt: number;
  restUntil: number | null;
  saved: boolean; // the server has everything in it that can be saved
};
const DRAFT = "selfmax.workout-draft";
const AUTOSAVE_MS = 1500;
const RETRY_MS = 15000;
const IDLE_MS = 6 * 3600 * 1000; // a saved workout left this long is over, so the form closes

function loadDraft(): Draft | null {
  try {
    return JSON.parse(localStorage.getItem(DRAFT) ?? "null");
  } catch {
    return null;
  }
}

function storeDraft(draft: Draft | null) {
  try {
    if (draft) localStorage.setItem(DRAFT, JSON.stringify(draft));
    else localStorage.removeItem(DRAFT);
  } catch {
    // no storage: the server still gets every finished set
  }
}

export const hasDraft = () => loadDraft() !== null;

// Put a logged workout in the draft, for the form to open.
export function openForEditing(workout: Workout) {
  const { performed_on, body_parts, exercises, notes } = workout;
  storeDraft({
    id: workout.id,
    original: JSON.stringify({ performed_on, body_parts, exercises, notes }),
    parts: body_parts,
    other: false,
    performedOn: performed_on,
    entries: exercises.map((e) => {
      const entry = fromExercise(e);
      return { ...entry, carried: false, sets: entry.sets.map((s) => ({ ...s, reps: s.target })) };
    }),
    planned: null,
    edited: true,
    notes: notes ?? "",
    progress: [], // "last time" would be the workouts after it
    touchedAt: Date.now(),
    restUntil: null,
    saved: true,
  });
}

const newId = () => crypto.randomUUID().replaceAll("-", "");
const typed = (value: string) => value !== "" && value !== "0";
const amount = (value: string) => value !== "" && Number(value) >= 0;
const setDone = (s: SetEntry) => amount(s.kg) && Number.isInteger(Number(s.reps)) && Number(s.reps) > 0;
const entryDone = (e: Entry) => (e.cardio ? !e.carried && toExercise(e).exercise !== null : e.sets.length > 0 && e.sets.every(setDone));

// What can be saved of an entry now (null if nothing is finished), and what is wrong with the rest.
// A planned set without reps is not done yet, not a mistake.
function toExercise(entry: Entry): { exercise: Exercise | null; problem: string } {
  const name = entry.name.trim();
  const blank = { name, sets: [], minutes: null, distance_km: null, segments: [] };
  if (!name) {
    const filled = typed(entry.minutes) || entry.sets.some((s) => typed(s.reps)) || entry.segments.some((g) => typed(g.minutes));
    return { exercise: null, problem: filled ? "Choose the exercise." : "" };
  }
  if (entry.cardio && entry.segments.length > 0) {
    const started = entry.segments.filter((g) => typed(g.minutes) || typed(g.speed));
    const done = started.filter((g) => Number(g.minutes) > 0 && (!g.speed || Number(g.speed) > 0) && (!g.incline || amount(g.incline)));
    const segments = done.map((g) => ({
      minutes: Number(g.minutes),
      speed_kmh: g.speed ? Number(g.speed) : null,
      incline_pct: g.incline ? Number(g.incline) : null,
    }));
    return {
      // The server works out the distance from the segments' speeds.
      exercise: segments.length > 0 ? { ...blank, minutes: segments.reduce((sum, g) => sum + g.minutes, 0), segments } : null,
      problem: done.length < started.length ? `${name}: each segment needs minutes, and numbers only.` : "",
    };
  }
  if (entry.cardio) {
    const ok = Number(entry.minutes) > 0 && (!entry.km || Number(entry.km) > 0);
    return {
      exercise: ok ? { ...blank, minutes: Number(entry.minutes), distance_km: entry.km ? Number(entry.km) : null } : null,
      problem: !ok && (typed(entry.minutes) || typed(entry.km)) ? `${name}: enter the minutes, and numbers only.` : "",
    };
  }
  const wrong = entry.sets.findIndex((s) => !setDone(s) && (typed(s.reps) || (s.kg !== "" && !amount(s.kg))));
  const sets = entry.sets.filter(setDone).map((s) => ({ weight_kg: Number(s.kg), reps: Number(s.reps) }));
  return {
    exercise: sets.length > 0 ? { ...blank, sets } : null,
    problem: wrong >= 0 ? `${name}, set ${wrong + 1}: enter kg (0 for bodyweight) and whole reps.` : "",
  };
}

type SaveStatus = { kind: "idle" } | { kind: "saving" } | { kind: "saved"; at: number } | { kind: "failed"; body: string; message: string; retry: boolean };

// Treadmill segments: minutes at a speed and incline, one row per change, with the totals below.
function Segments({ entry, onChange }: { entry: Entry; onChange: (segments: SegmentEntry[]) => void }) {
  const decimal = { inputMode: "decimal" as const };
  const set = (i: number, change: Partial<SegmentEntry>) => onChange(entry.segments.map((g, j) => (j === i ? { ...g, ...change } : g)));
  const minutes = entry.segments.reduce((sum, g) => sum + (Number(g.minutes) || 0), 0);
  const allSpeeds = entry.segments.every((g) => Number(g.speed) > 0);
  const km = entry.segments.reduce((sum, g) => sum + ((Number(g.minutes) || 0) / 60) * (Number(g.speed) || 0), 0);
  return (
    <div className="stack">
      <div className="segment-row muted small" aria-hidden="true">
        <span>min</span>
        <span>km/h</span>
        <span>incline %</span>
        <span />
      </div>
      {entry.segments.map((g, i) => (
        <div key={i} className="segment-row">
          <input aria-label={`Segment ${i + 1} minutes`} placeholder="min" {...decimal} value={g.minutes} onChange={(e) => set(i, { minutes: e.target.value })} />
          <input aria-label={`Segment ${i + 1} speed in km/h`} placeholder="km/h" {...decimal} value={g.speed} onChange={(e) => set(i, { speed: e.target.value })} />
          <input aria-label={`Segment ${i + 1} incline in %`} placeholder="%" {...decimal} value={g.incline} onChange={(e) => set(i, { incline: e.target.value })} />
          <button
            type="button"
            className="link"
            aria-label={`Remove segment ${i + 1}`}
            disabled={entry.segments.length === 1}
            onClick={() => onChange(entry.segments.filter((_, j) => j !== i))}
          >
            ×
          </button>
        </div>
      ))}
      <div className="workout-head">
        <button type="button" className="link" onClick={() => onChange([...entry.segments, blankSegment()])}>
          + Add segment
        </button>
        <span className="muted small tabular">
          {Math.round(minutes * 10) / 10} min{allSpeeds && km > 0 ? ` · ${Math.round(km * 100) / 100} km` : ""}
        </span>
      </div>
    </div>
  );
}

// A number field with − and + either side, for one-handed logging between sets.
function Stepper({
  label,
  unit,
  step,
  decimal = false,
  value,
  onChange,
}: {
  label: string;
  unit: string;
  step: number;
  decimal?: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  const current = Number(value) || 0;
  const nudge = (by: number) => onChange(String(Math.max(0, Math.round((current + by) * 100) / 100)));
  return (
    <span className="stepper">
      <button type="button" aria-label={`${label}: ${step} less`} disabled={current <= 0} onClick={() => nudge(-step)}>
        −
      </button>
      <input aria-label={label} placeholder={unit} inputMode={decimal ? "decimal" : "numeric"} value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="button" aria-label={`${label}: ${step} more`} onClick={() => nudge(step)}>
        +
      </button>
    </span>
  );
}

// Counts down the rest after a set, keeping the screen on until it is over. The end time is fixed,
// so it stays right after switching apps.
function RestTimer({ until, onChange }: { until: number; onChange: (until: number | null) => void }) {
  const [now, setNow] = useState(() => Date.now());
  const left = Math.max(0, Math.ceil((until - now) / 1000));
  const over = left === 0;
  useEffect(() => {
    setNow(Date.now());
    if (until <= Date.now()) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [until, over]);
  useEffect(() => {
    if (over) return;
    const lock = navigator.wakeLock?.request("screen").catch(() => null);
    return () => {
      lock?.then((l) => l?.release());
    };
  }, [over]);
  return (
    <div className={`rest${over ? " over" : ""}`}>
      <span role="timer">{over ? "Rest over: next set" : `Rest ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}</span>
      <span className="links">
        {!over && (
          <button type="button" className="link" onClick={() => onChange(until + 30000)}>
            +30 s
          </button>
        )}
        <button type="button" className="link" onClick={() => onChange(null)}>
          {over ? "Close" : "Skip"}
        </button>
      </span>
    </div>
  );
}

// Find an exercise by typing any part of its name, or pick a recent one.
function ExercisePicker({
  recent,
  groups,
  all,
  onPick,
  onCancel,
}: {
  recent: string[];
  groups: { label: string; names: string[] }[]; // the chosen parts' exercises
  all: { name: string; part: string }[];
  onPick: (name: string) => void;
  onCancel: (() => void) | null;
}) {
  const [query, setQuery] = useState("");
  const typedName = query.trim().split(/\s+/).join(" ");
  const words = exerciseKey(query).split(/[ -]/).filter(Boolean);
  const matches = (test: (text: string, word: string) => boolean) =>
    all.filter((e) => words.every((word) => test(` ${e.name} ${e.part}`.toLowerCase().replace(/[(-]/g, " "), word))).map((e) => e.name);
  // Names with words that start that way first ("lat" is lateral before plate).
  const found = [...new Set([...matches((text, word) => text.includes(` ${word}`)), ...matches((text, word) => text.includes(word))])];
  const exact = all.some((e) => exerciseKey(e.name) === exerciseKey(typedName));
  const shown =
    words.length > 0
      ? [{ label: found.length > 0 ? "Matches" : "No match in the list", names: found }]
      : [...(recent.length > 0 ? [{ label: "Recent", names: recent }] : []), ...groups];
  return (
    <div className="stack">
      <div className={onCancel ? "row search" : undefined}>
        <input
          type="search"
          aria-label="Search exercises"
          placeholder="Search exercises"
          value={query}
          maxLength={80}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault(); // not Save
            if (words.length > 0 && found.length > 0) onPick(found[0]);
          }}
        />
        {onCancel && (
          <button type="button" className="link" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
      <div className="picker">
        {shown.map((group) => (
          <div key={group.label}>
            <span className="label">{group.label}</span>
            {group.names.map((name) => (
              <button type="button" key={name} onClick={() => onPick(name)}>
                {name}
              </button>
            ))}
          </div>
        ))}
        {typedName && !exact && (
          <button type="button" className="new" onClick={() => onPick(typedName)}>
            Add “{typedName}” as your own
          </button>
        )}
      </div>
    </div>
  );
}

const DEFAULT_REST = 120; // seconds, for names not in the list
const RECENT = 8;

// While a workout is open: one exercise unfolded at a time, the others one line each.
export function WorkoutForm({
  preset,
  splits,
  catalogue,
  progress,
  workouts,
  onFocus,
  onClosed,
}: {
  preset: DayPlan | null;
  splits: Record<string, Split>;
  catalogue: CatalogueEntry[];
  progress: ExerciseProgress[];
  workouts: Workout[]; // newest first
  onFocus: (focus: boolean) => void;
  onClosed: (finished: string | null) => void; // remounts the form
}) {
  const [draft] = useState(loadDraft); // a workout still open from before
  const [id] = useState(() => draft?.id ?? newId());
  const original = draft?.original ?? null;
  const [parts, setParts] = useState<BodyPart[]>(draft?.parts ?? preset?.body_parts ?? []);
  const [other, setOther] = useState(draft?.other ?? false);
  const [choosing, setChoosing] = useState(parts.length === 0); // the group chips are shown
  const [performedOn, setPerformedOn] = useState(() => draft?.performedOn ?? today());
  const [entries, setEntries] = useState<Entry[]>(() => draft?.entries ?? (preset ? fromPlan(preset) : []));
  const [active, setActive] = useState<number | null>(() => (original ? 0 : firstOpen(entries))); // the unfolded exercise
  const [swapping, setSwapping] = useState(false); // the active exercise is being replaced
  const [planned, setPlanned] = useState<DayPlan | null>(draft ? draft.planned : preset); // the plan the entries came from
  const request = useRef(0); // only the latest group's plan is used
  const [edited, setEdited] = useState(draft?.edited ?? false); // the exercises, so a plan no longer replaces them
  const [notes, setNotes] = useState(draft?.notes ?? "");
  const [touchedAt, setTouchedAt] = useState<number | null>(draft?.touchedAt ?? null); // anything entered: null means nothing to keep
  const [before, setBefore] = useState<ExerciseProgress[] | null>(draft?.progress ?? null);
  const [restUntil, setRestUntil] = useState<number | null>(draft?.restUntil ?? null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState<SaveStatus>({ kind: "idle" });
  const focus = parts.length > 0 || other || touchedAt !== null;

  useEffect(() => onFocus(focus), [focus, onFocus]);

  // What to send: finished sets only. Minutes carried over from last time wait for a change or for Save.
  function collect(list: Entry[], withCarried: boolean) {
    const results = list.filter((e) => withCarried || !e.carried).map(toExercise);
    const exercises = results.flatMap((r) => (r.exercise ? [r.exercise] : []));
    const body =
      parts.length > 0 && exercises.length > 0
        ? JSON.stringify({ performed_on: performedOn, body_parts: parts, exercises, notes: notes || null })
        : null;
    return { exercises, body, problem: results.find((r) => r.problem)?.problem ?? "" };
  }
  const { exercises: finished, body, problem } = collect(entries, false);
  const synced = useRef(draft?.saved ? body : null); // what the server has
  const queue = useRef<Promise<unknown>>(Promise.resolve()); // one request at a time, so an older save never lands last
  const saved = body === null || body === synced.current;

  function enqueue(work: () => Promise<boolean>): Promise<boolean> {
    const result = queue.current.then(work);
    queue.current = result;
    return result;
  }

  function send(next: string): Promise<boolean> {
    return enqueue(async () => {
      if (next === synced.current) return true;
      setStatus({ kind: "saving" });
      try {
        const response = await fetch(`/v1/body/workouts/${id}`, {
          method: "PUT",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: next,
          keepalive: true, // finishes even if the app is closed
          signal: AbortSignal.timeout(30000),
        });
        if (response.ok) {
          synced.current = next;
          setStatus({ kind: "saved", at: Date.now() });
          return true;
        }
        const message = (await errorOf(response)).message ?? "Could not save the workout.";
        setStatus({ kind: "failed", body: next, message, retry: response.status >= 500 });
      } catch {
        setStatus({ kind: "failed", body: next, message: "No connection.", retry: true });
      }
      return false;
    });
  }

  function touch() {
    setTouchedAt(Date.now());
    setBefore((current) => current ?? progress);
    setError("");
  }

  function close(finishedId: string | null = null) {
    leave.current = () => {};
    storeDraft(null);
    onClosed(finishedId);
  }

  // Keep the draft on every change, and save it shortly after the last one.
  useEffect(() => {
    if (touchedAt === null) return;
    const kept = { id, original, parts, other, performedOn, entries, planned, edited, notes, touchedAt, restUntil, saved };
    storeDraft({ ...kept, progress: before ?? progress });
    if (saved && !problem && Date.now() - touchedAt > IDLE_MS) return close();
    if (body === null || saved || status.kind === "saving") return;
    if (status.kind === "failed" && !status.retry && status.body === body) return; // refused: wait for a change
    const timer = setTimeout(() => send(body), status.kind === "failed" ? RETRY_MS : AUTOSAVE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [parts, other, performedOn, entries, planned, edited, notes, touchedAt, restUntil, status]);

  // Leaving the tab or the app saves at once. Coming back the next day starts afresh.
  const leave = useRef(() => {});
  leave.current = () => {
    if (touchedAt === null) {
      if (performedOn !== today()) setPerformedOn(today());
    } else if (body !== null && !saved) send(body);
    else if (!problem && Date.now() - touchedAt > IDLE_MS) close();
  };
  useEffect(() => {
    const run = () => leave.current();
    document.addEventListener("visibilitychange", run);
    window.addEventListener("pagehide", run);
    window.addEventListener("online", run);
    return () => {
      document.removeEventListener("visibilitychange", run);
      window.removeEventListener("pagehide", run);
      window.removeEventListener("online", run);
      run();
    };
  }, []);

  // Fill in the plan for the chosen group, unless the form has been edited. Without a plan
  // (cardio only, or offline) start from the last workout of the same split.
  async function choose(nextParts: BodyPart[]) {
    setParts(nextParts);
    if (edited) return;
    const id = ++request.current;
    const last = splits[splitLabel(nextParts)]?.exercises ?? [];
    let plan: DayPlan | null = null;
    if (nextParts.length > 0) {
      try {
        const response = await fetch(`/v1/body/plan?${nextParts.map((p) => `parts=${p}`).join("&")}`, { credentials: "same-origin" });
        if (response.ok) plan = await response.json();
      } catch {
        // offline: the last workout below
      }
    }
    if (id !== request.current) return;
    const usable = plan && !plan.rest && plan.exercises.length > 0 ? plan : null;
    setPlanned(usable);
    setEntries(usable ? fromPlan(usable) : last.length > 0 ? last.map(fromExercise) : [blankEntry()]);
    setActive(0);
  }

  function toggle(part: BodyPart) {
    choose(parts.includes(part) ? parts.filter((p) => p !== part) : [...parts, part]);
  }

  function change(next: Entry[]) {
    touch();
    setEdited(true);
    setEntries(next);
  }

  function update(index: number, changes: Partial<Entry>) {
    change(entries.map((entry, i) => (i === index ? { ...entry, carried: false, ...changes } : entry)));
  }

  const listed = new Map(catalogue.map((e) => [e.name, e]));

  // Finishing a set today starts the rest before the next one.
  function updateSets(index: number, sets: SetEntry[]) {
    const old = entries[index].sets;
    if (sets.length === old.length && sets.some((s, i) => setDone(s) && !setDone(old[i]))) startRest(index, sets);
    update(index, { sets });
  }

  function startRest(index: number, sets: SetEntry[]) {
    const more = !sets.every(setDone) || entries.some((e, i) => i !== index && !entryDone(e));
    if (more && performedOn === today()) {
      setRestUntil(Date.now() + (listed.get(entries[index].name)?.rest_seconds || DEFAULT_REST) * 1000);
    }
  }

  const changeSet = (index: number, i: number, changes: Partial<SetEntry>) =>
    updateSets(index, entries[index].sets.map((s, j) => (j === i ? { ...s, ...changes } : s)));

  // One tap logs a set as planned. For a range that is last time's reps at the same weight, or the
  // low end. Reps already entered are never changed: the tap then only restarts the rest.
  function tick(index: number, i: number, p: ExerciseProgress | undefined) {
    const set = entries[index].sets[i];
    if (setDone(set)) return startRest(index, entries[index].sets);
    const repeat = set.target.includes("–") && p && Number(set.kg) === p.last_top_weight_kg;
    changeSet(index, i, { reps: repeat ? String(p.last_top_reps[0]) : String(parseInt(set.target, 10)) });
  }

  function unfold(index: number | null) {
    setActive(index);
    setSwapping(false);
    if (index !== null) requestAnimationFrame(() => document.querySelector(".exercise")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  function pick(index: number, name: string) {
    // Names you logged as minutes before (an old treadmill name, a sport) are cardio too.
    const known = listed.get(name)?.kind ?? (workouts.some((w) => w.exercises.some((e) => e.name === name && e.minutes !== null)) ? "cardio" : null);
    const cardio = known === null ? parts.every((part) => part === "cardio") : known === "cardio";
    const entry = entries[index];
    // A treadmill starts from your last treadmill session's segments, to change what differs.
    const lastSegments = workouts.flatMap((w) => w.exercises).find((e) => segmented(e.name) && e.segments?.length)?.segments ?? [];
    const p = progressByKey.get(exerciseKey(name));
    const kg = p ? String(p.suggested_weight_kg ?? p.last_top_weight_kg) : "";
    update(index, {
      name,
      cardio,
      carried: cardio && segmented(name) && lastSegments.length > 0,
      // Finished sets stay; the rest take this exercise's own weight.
      sets: cardio ? [] : (entry.sets.length > 0 ? entry.sets : blankSets(3)).map((s) => (setDone(s) ? s : { ...s, kg, target: s.target || "8–12" })),
      minutes: cardio ? entry.minutes : "",
      km: cardio ? entry.km : "",
      segments: cardio && segmented(name) ? (lastSegments.length > 0 ? lastSegments.map(toSegmentEntry) : [blankSegment()]) : [],
    });
    setSwapping(false);
  }

  // Save everything shown now, including minutes carried over from last time.
  async function saveNow(): Promise<boolean> {
    const all = collect(entries, true);
    if (all.body === null) {
      setError(all.problem || "Enter the reps for at least one set first.");
      return false;
    }
    touch();
    setError(all.problem);
    setEntries(entries.map((e) => ({ ...e, carried: false })));
    return (await send(all.body)) && !all.problem;
  }

  async function finish() {
    if (await saveNow()) close(original ? null : id);
  }

  async function discard() {
    if (!window.confirm(original ? "Put this workout back as it was?" : "Discard this workout? The sets saved so far are deleted too.")) return;
    setStatus({ kind: "saving" }); // holds back the next autosave
    const gone = original
      ? await send(original)
      : await enqueue(async () => {
          const response = await fetch(`/v1/body/workouts/${id}`, { method: "DELETE", credentials: "same-origin" }).catch(() => null);
          return response !== null && (response.ok || response.status === 404); // 404: nothing was saved yet
        });
    if (gone) return close();
    setStatus({ kind: "idle" });
    setError("That did not work. Try again when you are online.");
  }

  const setCount = finished.reduce((sum, e) => sum + e.sets.length, 0);
  const summary = `${finished.length} exercise${finished.length === 1 ? "" : "s"}${setCount > 0 ? `, ${setCount} set${setCount === 1 ? "" : "s"}` : ""}`;
  const time = (at: number) => new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  const waiting = entries.filter((e) => e.carried).map((e) => e.name);
  const statusText =
    status.kind === "failed" && !saved
      ? status.retry
        ? `${status.message} Kept on this phone; trying again soon.`
        : `Not saved: ${status.message}`
      : saved && waiting.length > 0
        ? `${waiting.join(", ")}: filled in from last time. Tap Save to log it.`
        : body === null
          ? "Saves by itself as you go."
          : saved
            ? `Saved${status.kind === "saved" ? ` ${time(status.at)}` : ""} · ${summary}`
            : "Saving…";

  const selected = splitLabel(parts);
  const last = splits[selected];
  const progressByKey = new Map((before ?? progress).map((p) => [exerciseKey(p.name), p]));
  const decimal = { inputMode: "decimal" as const };

  // For the picker: names from this group's workouts first, then the chosen parts, then everything on a search.
  const used = new Set(entries.map((e) => e.name));
  const recent = [
    ...new Set(
      workouts
        .flatMap((w) => w.exercises.filter((e) => splitLabel(w.body_parts) === selected || parts.includes(listed.get(e.name)?.body_part as BodyPart)))
        .map((e) => e.name),
    ),
  ]
    .filter((name) => !used.has(name))
    .slice(0, RECENT);
  const groups = BODY_PARTS.filter((part) => parts.includes(part)).map((part) => ({
    label: splitLabel([part]),
    names: catalogue.filter((e) => e.body_part === part && !used.has(e.name) && !recent.includes(e.name)).map((e) => e.name),
  }));
  const own = [...new Set(workouts.flatMap((w) => w.exercises.map((e) => e.name)))].filter((name) => !listed.has(name));
  const all = [...own.map((name) => ({ name, part: "" })), ...catalogue.map((e) => ({ name: e.name, part: e.body_part }))];

  // Sets at last time's top weight move to the suggested weight; lighter warm-up sets stay.
  function applySuggestion(index: number, p: ExerciseProgress) {
    update(index, {
      sets: entries[index].sets.map((s) => (Number(s.kg) === p.last_top_weight_kg ? { ...s, kg: String(p.suggested_weight_kg) } : s)),
    });
  }

  function progressText(entry: Entry): string {
    if (entryDone(entry)) return "✓";
    if (entry.cardio) return "";
    return `${entry.sets.filter(setDone).length}/${entry.sets.length}`;
  }

  // The exercise to go to next: the first unfinished one after this, or before it.
  const following = active === null ? null : [...entries.keys()].slice(active + 1).concat([...entries.keys()].slice(0, active)).find((i) => !entryDone(entries[i]));

  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        saveNow();
      }}
    >
      {focus && (
        <div className="section-head">
          <h2>{original ? `Edit ${selected}` : selected || "Choose what you train"}</h2>
          {parts.length > 0 && (
            <button type="button" className="link" onClick={() => setChoosing(!choosing)}>
              {choosing ? "Done" : "Change group"}
            </button>
          )}
        </div>
      )}
      {(choosing || parts.length === 0) && (
        <>
          {!focus && <span className="label">What did you train?</span>}
          <div className="chips">
            {Object.entries(splits).map(([label, split]) => (
              <button
                type="button"
                key={label}
                className={`chip${!other && selected === label ? " on" : ""}`}
                onClick={() => {
                  setOther(false);
                  setChoosing(false);
                  choose(split.body_parts);
                }}
              >
                {label}
              </button>
            ))}
            <button type="button" className={`chip${other ? " on" : ""}`} onClick={() => setOther(true)}>
              Other
            </button>
          </div>
          {other && (
            <div className="chips">
              {BODY_PARTS.map((part) => (
                <button type="button" key={part} className={`chip${parts.includes(part) ? " on" : ""}`} onClick={() => toggle(part)}>
                  {splitLabel([part])}
                </button>
              ))}
            </div>
          )}
        </>
      )}

      {parts.length > 0 && (
        <>
          {planned && planned.label === selected
            ? !edited && (
                <>
                  <p className="muted small">Tap ✓ to log a set as planned, or enter the reps you did. To undo a set, clear its reps.</p>
                  {planned.notes.map((note) => (
                    <p key={note} className="muted small">
                      {note}
                    </p>
                  ))}
                </>
              )
            : !edited &&
              last?.last_performed_on &&
              entries.length > 0 && (
                <p className="muted small">
                  From your last {selected} workout ({last.last_performed_on}). Change what&apos;s different.
                </p>
              )}
          {entries.map((entry, index) => {
            if (index !== active) {
              return (
                <button type="button" key={index} className={`folded${entryDone(entry) ? " done" : ""}`} aria-expanded={false} onClick={() => unfold(index)}>
                  <span>{entry.name || "New exercise"}</span>
                  <span className="tabular">{progressText(entry)}</span>
                </button>
              );
            }
            const p = entry.name ? progressByKey.get(exerciseKey(entry.name)) : undefined;
            const canUse =
              p?.suggestion === "increase" || p?.suggestion === "decrease"
                ? entry.sets.some((s) => Number(s.kg) === p.last_top_weight_kg) &&
                  !entry.sets.some((s) => Number(s.kg) === p.suggested_weight_kg) // already planned at the new weight
                : false;
            const advice = planned?.exercises.find((e) => e.name === entry.name)?.note ?? (p && loadHint(p));
            const picking = swapping || !entry.name;
            return (
              <div key={index} className="stack exercise">
                <div className="section-head">
                  <button type="button" className="fold" aria-expanded onClick={() => unfold(null)}>
                    {entry.name || "New exercise"}
                  </button>
                  <span className="links">
                    {entry.name && !swapping && (
                      <button type="button" className="link" onClick={() => setSwapping(true)}>
                        Swap
                      </button>
                    )}
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        const rest = entries.filter((_, i) => i !== index);
                        change(rest);
                        unfold(firstOpen(rest));
                      }}
                    >
                      Remove
                    </button>
                  </span>
                </div>
                {picking ? (
                  <ExercisePicker recent={recent} groups={groups} all={all} onPick={(name) => pick(index, name)} onCancel={entry.name ? () => setSwapping(false) : null} />
                ) : (
                  <>
                    {advice && !entry.cardio && (
                      <div className="hint">
                        <span className="muted small">{advice}</span>
                        {p && canUse && (
                          <button type="button" className="link quiet" onClick={() => applySuggestion(index, p)}>
                            Use {p.suggested_weight_kg} kg
                          </button>
                        )}
                      </div>
                    )}
                    {entry.cardio && entry.segments.length > 0 ? (
                      <Segments entry={entry} onChange={(segments) => update(index, { segments })} />
                    ) : entry.cardio ? (
                      <div className="row even">
                        <input aria-label="Minutes" placeholder="Minutes" {...decimal} value={entry.minutes} onChange={(e) => update(index, { minutes: e.target.value })} />
                        <input aria-label="Distance in km" placeholder="km (optional)" {...decimal} value={entry.km} onChange={(e) => update(index, { km: e.target.value })} />
                      </div>
                    ) : (
                      <>
                        <div className="set-row muted small" aria-hidden="true">
                          <span />
                          <span>kg</span>
                          <span>reps</span>
                          <span />
                        </div>
                        {entry.sets.map((set, i) => (
                          <div key={i} className="set-row">
                            <span className="muted small">Set {i + 1}</span>
                            <Stepper label={`Set ${i + 1} kg`} unit="kg" step={KG_STEP} decimal value={set.kg} onChange={(kg) => changeSet(index, i, { kg })} />
                            <Stepper label={`Set ${i + 1} reps`} unit={set.target || "reps"} step={1} value={set.reps} onChange={(reps) => changeSet(index, i, { reps })} />
                            <button
                              type="button"
                              className={`tick-set${setDone(set) ? " on" : ""}`}
                              aria-label={`Set ${i + 1} done`}
                              aria-pressed={setDone(set)}
                              disabled={!setDone(set) && (!amount(set.kg) || !set.target)}
                              onClick={() => tick(index, i, p)}
                            >
                              ✓
                            </button>
                          </div>
                        ))}
                        <div className="workout-head">
                          <button
                            type="button"
                            className="link quiet"
                            onClick={() => {
                              const previous = entry.sets[entry.sets.length - 1];
                              update(index, { sets: [...entry.sets, { kg: previous?.kg ?? "", reps: "", target: previous?.target ?? "" }] });
                            }}
                          >
                            + Add set
                          </button>
                          {entry.sets.length > 1 && (
                            <button type="button" className="link" onClick={() => update(index, { sets: entry.sets.slice(0, -1) })}>
                              Remove last set
                            </button>
                          )}
                        </div>
                      </>
                    )}
                    {entryDone(entry) && following !== undefined && following !== null && (
                      <button type="button" className="secondary" onClick={() => unfold(following)}>
                        Next: {entries[following].name || "new exercise"}
                      </button>
                    )}
                  </>
                )}
              </div>
            );
          })}
          <button
            type="button"
            className="link quiet"
            onClick={() => {
              change([...entries, blankEntry()]);
              unfold(entries.length);
            }}
          >
            + Add exercise
          </button>
          <div className="row">
            <input
              aria-label="Date"
              type="date"
              value={performedOn}
              onChange={(e) => {
                touch();
                setPerformedOn(e.target.value);
              }}
              required
            />
            <input
              aria-label="Notes"
              placeholder="Notes"
              value={notes}
              maxLength={500}
              onChange={(e) => {
                touch();
                setNotes(e.target.value);
              }}
            />
          </div>
          <div className="save-bar">
            {restUntil !== null && <RestTimer until={restUntil} onChange={setRestUntil} />}
            <span className={`small ${error || problem ? "error" : "muted tabular"}`} role="status">
              {error || problem || statusText}
            </span>
            <button type="submit">Save</button>
          </div>
          {touchedAt !== null && (
            <button type="button" className="secondary" onClick={finish}>
              {original ? "Finish editing" : "Finish workout"}
            </button>
          )}
        </>
      )}
      {focus && (
        <button type="button" className="link" onClick={touchedAt === null ? () => close() : discard}>
          {touchedAt === null ? "Cancel" : original ? "Undo changes" : "Discard workout"}
        </button>
      )}
    </form>
  );
}

function firstOpen(entries: Entry[]): number | null {
  const index = entries.findIndex((e) => !entryDone(e));
  return index >= 0 ? index : null;
}
