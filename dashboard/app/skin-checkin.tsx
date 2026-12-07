"use client";

import { useCallback, useEffect, useState } from "react";

import { HeatGrid, LineChart } from "./charts";
import { Skeleton } from "./ui";

// Mirror Observation, Comparison and SummaryDraft in app/skin/observations.py.
type Concern = "acne" | "dryness" | "oiliness" | "redness" | "pigmentation" | "texture";
type Level = "mild" | "moderate" | "severe";
type ConcernLevel = { concern: Concern; level: Level };
type Observation = {
  observed_on: string;
  overall: number;
  concerns: ConcernLevel[];
  note: string | null;
  photos_taken: boolean;
  reaction: boolean;
  suspects: { product_id: string; name: string }[];
};
type Product = { id: string; name: string; status: "active" | "retired"; last_used_on: string | null };
type Change = { label: string; before: number; after: number; direction: "better" | "worse" | "same" };
type Comparison = { title: string; before_checkins: number; after_checkins: number; changes: Change[] };
type Summary = { patterns: string[]; ideas: string[]; model: string };

type Data =
  | { state: "loading" }
  | { state: "ready"; observations: Observation[]; products: Product[]; progress: Comparison[] }
  | { state: "unavailable"; requestId?: string };

const CONCERNS: Concern[] = ["acne", "dryness", "oiliness", "redness", "pigmentation", "texture"];
const NEXT_LEVEL: Record<string, Level | null> = { none: "mild", mild: "moderate", moderate: "severe", severe: null };
const ARROW = { better: "↑ better", worse: "↓ worse", same: "≈ same" };
const RECENT_DAYS = 2; // products used this recently are offered first as suspects
const LEVEL: Record<Level, number> = { mild: 1, moderate: 2, severe: 3 };
const LEVEL_NAMES = ["None", "Mild", "Moderate", "Severe"];
const RATED = 30; // check-ins on the rating timeline
const WEEKS = 8; // weeks in the concern grid

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const localDate = (date = new Date()) => date.toLocaleDateString("en-CA"); // YYYY-MM-DD
const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const concernText = (concerns: ConcernLevel[]) => concerns.map((c) => `${capital(c.concern)} ${c.level}`).join(", ");
const mondayOf = (iso: string) => {
  const day = new Date(`${iso}T00:00:00`);
  day.setDate(day.getDate() - ((day.getDay() + 6) % 7));
  return localDate(day);
};

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadCheckIns(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/skin/observations", "/v1/skin/products", "/v1/skin/progress"].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [observations, products, progress] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", observations, products, progress };
  } catch {
    return { state: "unavailable" };
  }
}

export function SkinCheckInCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [summarising, setSummarising] = useState(false);
  const refresh = useCallback(() => loadCheckIns().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function send(url: string, method: string, body?: unknown): Promise<Response | null> {
    setError("");
    const response = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).catch(() => null);
    if (!response?.ok) setError((response && (await errorOf(response)).message) || "Could not save that. Try again.");
    return response;
  }

  async function save(day: string, body: unknown) {
    if ((await send(`/v1/skin/observations/${day}`, "PUT", body))?.ok) setEditing(false);
    await refresh();
  }

  async function remove(day: string) {
    if (!window.confirm(`Delete the check-in for ${shortDate(day)}?`)) return;
    await send(`/v1/skin/observations/${day}`, "DELETE");
    await refresh();
  }

  async function summarise() {
    setSummarising(true);
    const response = await send("/v1/skin/summary", "POST");
    if (response?.ok) setSummary(await response.json());
    setSummarising(false);
  }

  if (data.state === "loading") return <Skeleton />;
  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Check-in</h2>
        <p className="muted">Check-ins are unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { observations, products, progress } = data;
  const today = localDate();
  const todays = observations.find((o) => o.observed_on === today);

  return (
    <section className="card">
      <h2>Check-in</h2>
      {todays && !editing ? (
        <div className="workout-head">
          <span className="small">
            ✓ Today · {todays.overall}/5
            {todays.concerns.length > 0 && ` · ${concernText(todays.concerns)}`}
            {todays.reaction && " · reaction"}
          </span>
          <button type="button" className="link quiet" onClick={() => setEditing(true)}>
            Edit
          </button>
        </div>
      ) : (
        <CheckInForm
          key={todays ? "edit" : "new"}
          today={today}
          initial={todays}
          products={products}
          onSave={(body) => save(today, body)}
          onCancel={todays ? () => setEditing(false) : undefined}
        />
      )}

      <Trends observations={observations} />

      <details>
        <summary>Progress</summary>
        {progress.length === 0 ? (
          <p className="muted small">Comparisons appear once you have at least 3 check-ins on each side: the last 4 weeks and the 4 before, or before and since starting a product.</p>
        ) : (
          progress.map((comparison) => (
            <div key={comparison.title} className="workout">
              <strong className="small">{comparison.title}</strong>
              <div className="muted small">
                {comparison.before_checkins} check-ins before · {comparison.after_checkins} since
              </div>
              {comparison.changes.map((change) => (
                <div key={change.label} className="workout-head small">
                  <span>
                    {change.label}: {change.before} → {change.after}
                  </span>
                  <span className={change.direction === "same" ? "muted" : undefined}>{ARROW[change.direction]}</span>
                </div>
              ))}
            </div>
          ))
        )}
        <p className="muted small">
          Overall is 1–5 (higher is better); concerns score 0 (none) to 3 (severe). These compare what you recorded, not what caused it:
          products often take 4–8 weeks to show an effect, and season, sleep and stress change skin too.
        </p>
        {summary ? (
          <div className="stack">
            <span className="label">Summary · {summary.model}</span>
            <ul className="small">
              {summary.patterns.map((point, index) => (
                <li key={index}>{point}</li>
              ))}
            </ul>
            {summary.ideas.length > 0 && (
              <>
                <span className="label">Ideas to consider</span>
                <ul className="small">
                  {summary.ideas.map((idea, index) => (
                    <li key={index}>{idea}</li>
                  ))}
                </ul>
              </>
            )}
            <p className="muted small">Not medical advice. For anything severe, spreading or persistent, see a dermatologist.</p>
          </div>
        ) : (
          <div className="stack">
            <button type="button" className="secondary" disabled={summarising || observations.length < 3} onClick={summarise}>
              {summarising ? "Summarising…" : "Summarise with Gemini"}
            </button>
            <span className="muted small">Sends your last 28 check-ins and routine product names to Gemini. No photos.</span>
          </div>
        )}
      </details>

      <details>
        <summary>History ({observations.length})</summary>
        {observations.length === 0 && <p className="muted small">No check-ins yet.</p>}
        {observations.map((o) => (
          <div key={o.observed_on} className="workout">
            <div className="workout-head">
              <strong className="small">
                {shortDate(o.observed_on)} · {o.overall}/5
                {o.reaction && " · reaction"}
              </strong>
              <button type="button" className="link" onClick={() => remove(o.observed_on)}>
                Delete
              </button>
            </div>
            {o.concerns.length > 0 && <div className="small">{concernText(o.concerns)}</div>}
            {o.suspects.length > 0 && <div className="small">Suspected: {o.suspects.map((s) => s.name).join(", ")}</div>}
            {o.note && <div className="muted small">{o.note}</div>}
            {o.photos_taken && <div className="muted small">Photos in Apple Photos ({shortDate(o.observed_on)})</div>}
          </div>
        ))}
      </details>
      {error && <p className="error">{error}</p>}
    </section>
  );
}

// Overall rating per check-in, with reactions ringed, and each concern's worst level per week.
function Trends({ observations }: { observations: Observation[] }) {
  if (observations.length < 2) return null;
  const rated = observations.slice(0, RATED).reverse(); // oldest first
  const first = rated[0];
  const last = rated[rated.length - 1];
  const change = last.overall - first.overall;
  const reactions = rated.filter((o) => o.reaction).length;
  const ratingSummary = `${last.overall}/5 now, ${change === 0 ? "same as" : change > 0 ? `up ${change} from` : `down ${-change} from`} ${shortDate(first.observed_on)}`;

  const thisWeek = mondayOf(localDate());
  const weeks = Array.from({ length: WEEKS }, (_, i) => {
    const day = new Date(`${thisWeek}T00:00:00`);
    day.setDate(day.getDate() - (WEEKS - 1 - i) * 7);
    return localDate(day);
  });
  const byWeek = new Map<string, Observation[]>();
  observations.forEach((o) => byWeek.set(mondayOf(o.observed_on), [...(byWeek.get(mondayOf(o.observed_on)) ?? []), o]));
  const worst = (concern: Concern, week: string): number | null => {
    const list = byWeek.get(week);
    if (!list) return null;
    return Math.max(
      0,
      ...list.map((o) => {
        const found = o.concerns.find((c) => c.concern === concern);
        return found ? LEVEL[found.level] : 0;
      }),
    );
  };
  const rows = CONCERNS.map((concern) => ({
    label: capital(concern),
    cells: weeks.map((week) => {
      const level = worst(concern, week);
      const checkins = byWeek.get(week)?.length ?? 0;
      return {
        level,
        readout:
          level === null
            ? `Week of ${shortDate(week)} · no check-in`
            : `Week of ${shortDate(week)} · ${capital(concern)}: ${LEVEL_NAMES[level].toLowerCase()} · worst of ${checkins} check-in${checkins === 1 ? "" : "s"}`,
      };
    }),
  }));
  const counted = weeks.filter((week) => byWeek.has(week)).length;
  const seen = rows.map((row) => ({ label: row.label, weeks: row.cells.filter((c) => (c.level ?? 0) > 0).length })).sort((a, b) => b.weeks - a.weeks);
  const heatSummary = seen[0].weeks ? `${seen[0].label} showed up in ${seen[0].weeks} of ${counted} weeks with a check-in` : `No concerns in the last ${WEEKS} weeks`;

  return (
    <div className="stack">
      <div className="section-head">
        <span className="label">Overall · 1 bad to 5 great</span>
        {reactions > 0 && (
          <span className="legend">
            <i className="key mark" /> Reaction
          </span>
        )}
      </div>
      <LineChart
        points={rated.map((o) => ({
          value: o.overall,
          readout: `${shortDate(o.observed_on)} · ${o.overall}/5${o.concerns.length ? ` · ${concernText(o.concerns)}` : ""}${o.reaction ? " · reaction" : ""}`,
        }))}
        marks={rated.map((o) => o.reaction)}
        domain={[1, 5]}
        label="Overall skin rating per check-in"
        summary={ratingSummary}
        table={{
          head: ["Day", "Overall", "Concerns", "Reaction"],
          rows: rated.map((o) => [shortDate(o.observed_on), `${o.overall}/5`, concernText(o.concerns) || "—", o.reaction ? "Yes" : "—"]),
        }}
        start={shortDate(first.observed_on)}
        end={shortDate(last.observed_on)}
      />
      <span className="label">Concerns · worst each week</span>
      <HeatGrid
        rows={rows}
        label={`Skin concerns by week for ${WEEKS} weeks`}
        summary={heatSummary}
        table={{
          head: ["Week of", ...rows.map((row) => row.label)],
          rows: weeks.map((week, i) => [shortDate(week), ...rows.map((row) => (row.cells[i].level === null ? "—" : LEVEL_NAMES[row.cells[i].level as number]))]),
        }}
        start={shortDate(weeks[0])}
        end="This week"
        legend={LEVEL_NAMES.map((name, level) => ({ level, name }))}
      />
    </div>
  );
}

function CheckInForm({
  today,
  initial,
  products,
  onSave,
  onCancel,
}: {
  today: string;
  initial?: Observation;
  products: Product[];
  onSave: (body: unknown) => void;
  onCancel?: () => void;
}) {
  const [overall, setOverall] = useState<number | null>(initial?.overall ?? null);
  const [concerns, setConcerns] = useState<ConcernLevel[]>(initial?.concerns ?? []);
  const [note, setNote] = useState(initial?.note ?? "");
  const [photos, setPhotos] = useState(initial?.photos_taken ?? false);
  const [reaction, setReaction] = useState(initial?.reaction ?? false);
  const [suspects, setSuspects] = useState<string[]>(initial?.suspects.map((s) => s.product_id) ?? []);

  const recentSince = new Date(`${today}T00:00:00`);
  recentSince.setDate(recentSince.getDate() - RECENT_DAYS);
  const isRecent = (p: Product) => p.last_used_on !== null && p.last_used_on >= localDate(recentSince);
  const candidates = products
    .filter((p) => p.status === "active" || suspects.includes(p.id))
    .sort((a, b) => Number(isRecent(b)) - Number(isRecent(a)));

  function cycle(concern: Concern) {
    const current = concerns.find((c) => c.concern === concern);
    const next = NEXT_LEVEL[current?.level ?? "none"];
    const others = concerns.filter((c) => c.concern !== concern);
    setConcerns(next ? [...others, { concern, level: next }].sort((a, b) => CONCERNS.indexOf(a.concern) - CONCERNS.indexOf(b.concern)) : others);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    onSave({ overall, concerns, note: note || null, photos_taken: photos, reaction, suspects: reaction ? suspects : [] });
  }

  return (
    <form className="stack" onSubmit={submit}>
      <span className="label">How is your skin today? 1 bad · 5 great</span>
      <div className="chips">
        {[1, 2, 3, 4, 5].map((n) => (
          <button type="button" key={n} className={`chip${overall === n ? " on" : ""}`} onClick={() => setOverall(n)}>
            {n}
          </button>
        ))}
      </div>
      <span className="label">Concerns · tap again for more severe</span>
      <div className="chips">
        {CONCERNS.map((concern) => {
          const level = concerns.find((c) => c.concern === concern)?.level;
          return (
            <button type="button" key={concern} className={`chip${level ? " on" : ""}`} onClick={() => cycle(concern)}>
              {capital(concern)}
              {level && ` · ${level}`}
            </button>
          );
        })}
      </div>
      <textarea aria-label="Note" placeholder="Note (optional)" value={note} maxLength={300} rows={2} onChange={(e) => setNote(e.target.value)} />
      <label className="check">
        <input type="checkbox" checked={photos} onChange={(e) => setPhotos(e.target.checked)} />
        <span>Took photos (they stay in Apple Photos)</span>
      </label>
      <label className="check">
        <input type="checkbox" checked={reaction} onChange={(e) => setReaction(e.target.checked)} />
        <span>Reaction: irritation, stinging or a breakout</span>
      </label>
      {reaction && candidates.length > 0 && (
        <>
          <span className="label">Suspected products · recently used first</span>
          <div className="chips">
            {candidates.map((p) => (
              <button
                type="button"
                key={p.id}
                className={`chip${suspects.includes(p.id) ? " on" : ""}`}
                onClick={() => setSuspects(suspects.includes(p.id) ? suspects.filter((id) => id !== p.id) : [...suspects, p.id].slice(0, 5))}
              >
                {p.name}
              </button>
            ))}
          </div>
        </>
      )}
      {onCancel ? (
        <div className="row even">
          <button type="submit" disabled={overall === null}>
            Save check-in
          </button>
          <button type="button" className="secondary" onClick={onCancel}>
            Cancel
          </button>
        </div>
      ) : (
        <button type="submit" disabled={overall === null}>
          Save check-in
        </button>
      )}
    </form>
  );
}
