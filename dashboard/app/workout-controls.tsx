import { useEffect, useState } from "react";
import { exerciseKey } from "./workouts";

// A number field with − and + either side, for one-handed logging between sets.
export function Stepper({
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
      <input
        aria-label={label}
        placeholder={unit}
        inputMode={decimal ? "decimal" : "numeric"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <button type="button" aria-label={`${label}: ${step} more`} onClick={() => nudge(step)}>
        +
      </button>
    </span>
  );
}

// Counts down the rest after a set, keeping the screen on until it is over. The end time is fixed,
// so it stays right after switching apps.
export function RestTimer({ until, onChange }: { until: number; onChange: (until: number | null) => void }) {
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
export function ExercisePicker({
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

export function Elapsed({ start }: { start: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const n = Math.max(0, Math.floor((now - start) / 1000));
  return (
    <span className="tabular">
      {Math.floor(n / 60)}:{String(n % 60).padStart(2, "0")}
    </span>
  );
}
