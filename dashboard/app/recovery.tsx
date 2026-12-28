"use client";

import { useEffect, useState } from "react";

const labels = {
  sleep_score: "Sleep score",
  recovery: "Recovery",
  effort: "Effort",
  total_kcal: "Total kcal",
  active_kcal: "Active kcal",
  resting_kcal: "Resting kcal",
  steps: "Steps",
  distance_km: "Distance (km)",
  sleep_minutes: "Sleep (min)",
  deep_minutes: "Deep sleep (min)",
  rem_minutes: "REM (min)",
  hrv: "HRV (ms)",
  resting_hr: "Resting HR (bpm)",
  stress: "Stress",
  spo2: "SpO₂ (%)",
  respiration: "Breaths/min",
  training_load: "Training load",
  vo2_max: "VO₂ max",
};
type Key = keyof typeof labels;
const keys = Object.keys(labels) as Key[];
type Metrics = Partial<Record<Key, number | null>>;
type Day = {
  day: string;
  revision: number;
  metrics: Metrics;
  eaten: number | null;
  burned: number | null;
  balance: number | null;
  complete: boolean;
  protein: number | null;
};
export type Report = {
  days: Day[];
  food_target: number | null;
  count: number;
  goal: string | null;
  week_balance: number | null;
  reasons: string[];
  insights: string[];
};
const number = (n: number | null | undefined) => (n == null ? "—" : Math.round(n).toLocaleString("en-IN"));
const signed = (n: number | null) => (n && n > 0 ? "+" : "") + number(n);

function useReport(update?: unknown) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState(false);
  const [version, reload] = useState(0);
  useEffect(() => {
    let active = true;
    fetch("/v1/body/recovery", { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw Error();
        const data = await res.json();
        if (active) {
          setReport(data);
          setError(false);
        }
      })
      .catch(() => {
        if (active) setError(true);
      });
    return () => {
      active = false;
    };
  }, [version, update]);
  return {
    report,
    pending: error ? (
      <button className="link" onClick={() => reload(version + 1)}>
        Retry recovery
      </button>
    ) : !report ? (
      <p className="muted small">Loading recovery…</p>
    ) : null,
  };
}

export function Energy({ review, update, plan, shorten }: { review?: boolean; update?: unknown; plan?: boolean; shorten?: () => void }) {
  const { report, pending } = useReport(update);
  if (pending || !report) return pending;
  const d = report.days[0];
  const metrics = d.metrics;
  return (
    <section className="card energy">
      <div className="section-head">
        <h2>{review ? "Energy · last 7 days" : plan ? "Readiness" : "Daily balance"}</h2>
        <a className="text-link" href="#body/recovery">
          {d.revision ? "Review band" : "+ Noise REP"}
        </a>
      </div>
      {review ? (
        <>
          <strong>
            {report.count ? signed(report.week_balance) + " kcal estimated" : "No confirmed days"} · {report.count}/7 complete
          </strong>
          <div className="energy-week small">
            <span>Date</span>
            <span>Eaten</span>
            <span>Burn</span>
            <span>Net kcal</span>
            {report.days.slice(0, 7).map((day) => (
              <div key={day.day}>
                <span>{day.day.slice(5).split("-").reverse().join("/")}</span>
                <span>{number(day.eaten)}</span>
                <span>{number(day.burned)}</span>
                <strong>{day.complete ? signed(day.balance) : "—"}</strong>
              </div>
            ))}
          </div>
          <p className="muted small">
            Only days with confirmed meals and full-day burn count. A negative value means an estimated deficit.
          </p>
          {report.insights.map((s) => (
            <p key={s} className="small">
              {s}
            </p>
          ))}
        </>
      ) : (
        <>
          {!plan && (
            <div className="energy-figures">
              {["Eaten", "Burned", d.complete ? "Net kcal" : "Net so far"].map((s, i) => (
                <div key={s}>
                  <span className="label">{s}</span>
                  <strong>{i === 2 ? signed(d.balance) : number(i ? d.burned : d.eaten)}</strong>
                </div>
              ))}
            </div>
          )}
          {!plan && (
            <p className="muted small">
              {report.goal && report.goal + " · "}
              {d.burned == null
                ? "Add total burn or both active and resting kcal to estimate your balance."
                : "Estimated kcal eaten minus total burn. Workouts are already included."}
            </p>
          )}
          {!plan && report.food_target && d.eaten != null && d.eaten > report.food_target && d.balance != null && (
            <p className="small">
              {number(d.eaten - report.food_target)} kcal above your food target.{" "}
              {d.balance === 0
                ? "Estimated energy is even"
                : "Estimated " + (d.balance < 0 ? "deficit" : "surplus") + " of " + number(Math.abs(d.balance)) + " kcal"}
              {d.complete ? "." : " so far."}
            </p>
          )}
          {d.revision > 0 && (
            <div className="rep-scores small">
              <span>
                Sleep <b>{number(metrics.sleep_score)}</b>
              </span>
              <span>
                Recovery <b>{number(metrics.recovery)}</b>
              </span>
              <span>
                Effort <b>{number(metrics.effort)}</b>
              </span>
            </div>
          )}
          {plan && !d.revision && <p className="muted small">Add sleep, recovery and effort before choosing a session.</p>}
          {!!report.reasons.length && (
            <div className="stack">
              <p className="small">{report.reasons.join(" · ")}. Consider a lighter session or rest. Your training plan stays in place.</p>
              {shorten ? (
                <button className="link" onClick={shorten}>
                  Preview short session
                </button>
              ) : (
                !plan && (
                  <a className="text-link" href="#body/plan">
                    Review workout
                  </a>
                )
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

async function readScreenshot(file: File) {
  if (file.size > 8_000_000) throw Error("Choose a screenshot under 8 MB.");
  const url = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(Error("Unable to open this file."));
    reader.readAsDataURL(file);
  });
  const res = await fetch("/v1/body/recovery/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data: url.split(",")[1] }),
  });
  if (!res.ok) throw Error("Couldn’t read this screenshot. Try a crop or enter the figures.");
  return (await res.json()) as { day: string | null; metrics: Metrics; unclear: Key[] };
}

export function RecoveryEditor() {
  const { report, pending } = useReport();
  const [edits, setEdits] = useState<Record<string, Day>>({});
  const [index, setIndex] = useState(0);
  const [saved, setSaved] = useState("");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!report || pending) return pending;
  const days = report.days.map((d) => edits[d.day] ?? d);
  const day = days[index];
  return (
    <section className="card wide">
      <div className="section-head">
        <h2>Noise REP</h2>
        <a className="text-link" href="#review">
          Weekly review
        </a>
      </div>
      <label>
        <span className="label">Reading date</span>
        <select
          disabled={busy}
          value={index}
          onChange={(e) => {
            if (dirty && !confirm("Discard changes to this reading?")) return;
            setIndex(Number(e.target.value));
            setSaved("");
            setDirty(false);
          }}
        >
          {days.map((d, i) => (
            <option key={d.day} value={i}>
              {i === 0 ? "Today · " : ""}
              {d.day}
              {d.complete ? " · Complete" : d.revision ? " · Partial" : ""}
            </option>
          ))}
        </select>
      </label>
      {saved && !dirty && <p role="status">{saved}</p>}
      <ReadingForm
        key={day.day}
        day={day}
        busy={busy}
        setBusy={setBusy}
        dirty={() => setDirty(true)}
        onSave={(metrics, complete) => {
          setEdits({ ...edits, [day.day]: { ...day, metrics, complete, revision: day.revision + 1 } });
          setDirty(false);
          setSaved("Saved for " + day.day + (complete ? " · Complete" : " · Partial"));
        }}
      />
    </section>
  );
}

function ReadingForm({
  day,
  busy,
  setBusy,
  dirty,
  onSave,
}: {
  day: Day;
  busy: boolean;
  setBusy: (b: boolean) => void;
  dirty: () => void;
  onSave: (m: Metrics, c: boolean) => void;
}) {
  const [m, set] = useState(day.metrics);
  const [complete, confirmDay] = useState(day.complete);
  const [notes, explain] = useState<string[]>([]);
  const [error, fail] = useState("");
  const burn = m.total_kcal ?? (m.active_kcal != null && m.resting_kcal != null ? m.active_kcal + m.resting_kcal : null);
  async function scan(files: File[]) {
    setBusy(true);
    fail("");
    const next = { ...m },
      messages: string[] = [];
    for (const file of files) {
      try {
        const result = await readScreenshot(file);
        if (result.day && result.day !== day.day) {
          messages.push(file.name + " skipped · select " + result.day + " first.");
          continue;
        }
        if (!result.day) messages.push(file.name + " · Verify the date. No single date was readable.");
        if (result.unclear.length) messages.push("Check " + result.unclear.map((k) => labels[k]).join(", "));
        const found = keys.filter((k) => result.metrics[k] != null);
        messages.push(
          file.name + (found.length ? " · " + found.map((k) => labels[k]).join(", ") : " · No values found. Try a clearer crop."),
        );
        for (const k of found) {
          if (next[k] != null && next[k] !== result.metrics[k])
            messages.push(labels[k] + " changed from " + next[k] + " to " + result.metrics[k]);
          next[k] = result.metrics[k];
        }
        if (found.length) {
          dirty();
          confirmDay(false);
        }
      } catch (e) {
        messages.push(file.name + " · " + (e as Error).message);
      }
    }
    set(next);
    explain(messages);
    setBusy(false);
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    fail("");
    try {
      const res = await fetch("/v1/body/recovery", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ day: day.day, metrics: m, revision: day.revision, complete, food_kcal: day.eaten }),
      });
      const result = await res.json();
      if (!res.ok)
        throw Error(result.message || (typeof result.detail === "string" && result.detail) || "Check the figures and try again.");
      onSave(m, complete);
      explain([]);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={save}>
      <label>
        <span className="label">Add screenshots for this date</span>
        <input
          type="file"
          multiple
          accept="image/png,image/jpeg,image/webp"
          disabled={busy}
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            e.target.value = "";
            if (files.length) scan(files);
          }}
        />
      </label>
      <p className="small muted">
        Selfmax reads images on the server without saving them. Check each figure before saving. Later readings replace matching values.
      </p>
      <div aria-live="polite" className="rep-notes">
        {notes.map((n, i) => (
          <p className="small" key={i}>
            {n}
          </p>
        ))}
      </div>
      <div className="rep-fields">
        {keys.map((k) => (
          <label key={k}>
            <span className="label">{labels[k]}</span>
            <input
              type="number"
              inputMode="decimal"
              step="any"
              min="0"
              max={keys.slice(0, 3).includes(k) ? 100 : undefined}
              disabled={busy}
              placeholder="—"
              value={m[k] ?? ""}
              onChange={(e) => {
                set({ ...m, [k]: e.target.value === "" ? null : Number(e.target.value) });
                dirty();
                confirmDay(false);
              }}
            />
          </label>
        ))}
      </div>
      <p className="small muted">
        Total burn takes priority. Leave it blank to use resting + active kcal. Sleep, recovery and effort use a 0–100 scale.
      </p>
      <strong>
        Eaten {number(day.eaten)} · Burned {number(burn)} · Net {signed(day.eaten != null && burn ? day.eaten - burn : null)} kcal
      </strong>
      <label className="rep-confirm">
        <input
          type="checkbox"
          checked={complete}
          disabled={busy || day.eaten == null || !burn}
          onChange={(e) => {
            confirmDay(e.target.checked);
            dirty();
          }}
        />{" "}
        Meals and burn cover the full day
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button disabled={busy}>{busy ? "Working…" : "Save reading"}</button>
    </form>
  );
}
