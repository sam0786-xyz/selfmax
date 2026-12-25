// Types and small helpers shared by the Body cards (body.tsx) and the workout form (workout-form.tsx).

// Mirror BodyPart, Exercise, Workout, Split and ExerciseProgress in app/body/workouts.py, and CatalogueEntry in app/body/exercises.py.
export const BODY_PARTS = ["chest", "back", "shoulders", "biceps", "triceps", "legs", "core", "cardio"] as const;
export type BodyPart = (typeof BODY_PARTS)[number];
export type WorkoutSet = { weight_kg: number; reps: number; kind?: "working" | "warm-up" | "build-up" | "top" | "back-off" };
export type Effort = "Easy" | "Hard" | "Max";
export type Session = {
  short: boolean;
  planned_sets: number;
  duration_seconds: number;
  energy: "Low" | "Normal" | "High" | null;
  sleep_hours: number | null;
  sore: boolean;
};
export type LiftSettings = {
  step: number;
  low: number;
  high: number;
  rest: number;
  setup: string;
  per_hand: boolean;
  preference: "normal" | "prefer" | "exclude";
};
export type TrainingProfile = {
  days: number[];
  minutes: number;
  goal: string;
  experience: string;
  lifts: Record<string, LiftSettings>;
};
export const defaults: TrainingProfile = { days: [0, 1, 2, 3, 4, 5], minutes: 60, goal: "Muscle growth", experience: "Regular", lifts: {} };
export type Segment = { minutes: number; speed_kmh: number | null; incline_pct: number | null };
export type Exercise = {
  effort?: Effort | null;
  name: string;
  sets: WorkoutSet[];
  minutes: number | null;
  distance_km: number | null;
  segments: Segment[];
};
export type Workout = {
  status: "draft" | "finished";
  revision: number;
  session: Session;
  id: string;
  performed_on: string;
  body_parts: BodyPart[];
  exercises: Exercise[];
  notes: string | null;
};
export type Split = { body_parts: BodyPart[]; last_performed_on: string | null; log: string; exercises: Exercise[] };
export type CatalogueEntry = { name: string; body_part: BodyPart; kind: "strength" | "cardio"; rest_seconds: number };
// Mirror PlannedExercise and DayPlan in app/body/plan.py.
export type PlannedSet = { kind: "build-up" | "top" | "back-off"; weight_kg: number | null; reps: string };
export type PlannedExercise = {
  seconds: number;
  alternatives?: string[];
  name: string;
  body_part: BodyPart | null;
  assisted: boolean;
  weight_kg: number | null;
  sets: PlannedSet[];
  note: string;
};
export type DayPlan = {
  minutes: number;
  short?: boolean;
  date: string;
  rest: boolean;
  body_parts: BodyPart[];
  label: string;
  done: boolean;
  notes: string[];
  exercises: PlannedExercise[];
};
export type ExerciseProgress = {
  name: string;
  sessions: number;
  last_performed_on: string;
  last_top_weight_kg: number;
  last_volume_kg: number;
  previous_top_weight_kg: number | null;
  best_top_weight_kg: number;
  last_top_reps: number[];
  assisted: boolean; // the weight is assistance: less is harder
  suggestion: "increase" | "keep" | "decrease" | null;
  target_reps: string;
  last_effort: string | null;
  suggested_weight_kg: number | null;
  history: { performed_on: string; weight_kg: number; reps: number }[]; // oldest first
};
// Mirror WorkoutSummary and WeeklySets in app/body/insights.py.
export type WorkoutSummary = {
  label: string;
  performed_on: string;
  exercises: number;
  sets: number;
  minutes: number;
  volume_kg: number;
  previous_on: string | null;
  previous_volume_kg: number | null;
  bests: { name: string; assisted: boolean; set: WorkoutSet; previous: WorkoutSet }[];
  next: { name: string; assisted: boolean; weight_kg: number; reps: string }[];
};
export type WeeklySets = { muscles: { muscle: string; sets: number; target: number }[]; uncounted: number };

export async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

// Mirrors canonical_parts and split_label in app/body/workouts.py: cardio is a split only on its own.
export function splitLabel(parts: BodyPart[]): string {
  return BODY_PARTS.filter((part) => parts.includes(part) && (part !== "cardio" || parts.length === 1))
    .map((part) => part[0].toUpperCase() + part.slice(1))
    .join(" + ");
}

// Same format as the text log: repeated sets written once with x count; cardio as minutes and km.
// Mirrors format_segment in app/body/workouts.py.
export const formatSegment = (s: Segment) =>
  `${s.minutes} min @${s.speed_kmh !== null ? ` ${s.speed_kmh} km/h` : ""}${s.incline_pct !== null ? ` ${s.incline_pct}%` : ""}`;

export function formatSets(exercise: Exercise): string {
  if (exercise.segments?.length) {
    const distance = exercise.distance_km !== null ? `, ${exercise.distance_km} km` : "";
    return `${exercise.segments.map(formatSegment).join(", ")} (${exercise.minutes} min${distance})`;
  }
  if (exercise.minutes !== null) return `${exercise.minutes} min${exercise.distance_km !== null ? `, ${exercise.distance_km} km` : ""}`;
  const sets = exercise.sets;
  const groups: { set: WorkoutSet; count: number }[] = [];
  for (const set of sets) {
    const last = groups[groups.length - 1];
    if (last && last.set.weight_kg === set.weight_kg && last.set.reps === set.reps) last.count += 1;
    else groups.push({ set, count: 1 });
  }
  return groups.map(({ set, count }) => `${set.weight_kg}x${set.reps}${count > 1 ? `x${count}` : ""}`).join(", ");
}

// Mirrors exercise_key in app/body/workouts.py.
export function exerciseKey(name: string) {
  const key = name.toLowerCase().trim().replace(/\s+/g, " ");
  return key === "bench press" ? "barbell bench press" : key === "lat pull down" ? "lat pulldown" : key;
}

// On an assisted machine the weight is help, so the words say so and progress means less of it.
export const kgText = (kg: number, assisted: boolean) => `${kg} kg${assisted ? " assistance" : ""}`;

export function loadHint(p: ExerciseProgress): string {
  const a = p.assisted;
  const last = `Last: ${kgText(p.last_top_weight_kg, a)} × ${p.last_top_reps.join(", ")}`;
  const next = p.suggested_weight_kg === null ? "" : kgText(p.suggested_weight_kg, a);
  return last + ". Next target · " + (next || "bodyweight") + " × " + p.target_reps;
}

export function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export const shortDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
export const longDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
