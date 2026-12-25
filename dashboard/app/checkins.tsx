"use client";

import { useCallback, useEffect, useState } from "react";

import { LineChart } from "./charts";

// Mirrors CheckIn in app/body/checkins.py. The photos themselves stay in Apple Photos.
type CheckIn = {
  id: string;
  checked_on: string;
  weight_kg: number | null;
  waist_cm: number | null;
  photos_taken: boolean;
  notes: string | null;
};

type Data = { state: "loading" } | { state: "ready"; checkins: CheckIn[] } | { state: "unavailable" };

const DUE_DAYS = 7; // Mirrors DUE_DAYS in app/body/checkins.py.

function localDate(date: Date): string {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function shortDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

function daysBetween(from: string, to: string): number {
  return Math.round((new Date(`${to}T00:00:00`).getTime() - new Date(`${from}T00:00:00`).getTime()) / 86400000);
}

// "−0.6" / "+1" / "±0", for changes between check-ins.
function signed(value: number): string {
  const rounded = Math.round(value * 10) / 10;
  if (rounded === 0) return "±0";
  return `${rounded > 0 ? "+" : "−"}${Math.abs(rounded)}`;
}

// The change in one measurement from the nearest earlier check-in that recorded it.
function change(checkins: CheckIn[], index: number, field: "weight_kg" | "waist_cm"): string | null {
  const value = checkins[index][field];
  const before = checkins.slice(index + 1).find((c) => c[field] !== null)?.[field];
  return value !== null && before != null ? signed(value - before) : null;
}

export function CheckInCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/v1/body/checkins", { credentials: "same-origin" });
      setData(response.ok ? { state: "ready", checkins: await response.json() } : { state: "unavailable" });
    } catch {
      setData({ state: "unavailable" });
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function remove(checkin: CheckIn) {
    if (!window.confirm(`Delete the check-in from ${shortDate(checkin.checked_on)}?`)) return;
    await fetch(`/v1/body/checkins/${checkin.id}`, { method: "DELETE", credentials: "same-origin" });
    refresh();
  }

  const today = localDate(new Date());
  const checkins = data.state === "ready" ? data.checkins : [];
  const last = checkins[0];
  const daysSince = last ? daysBetween(last.checked_on, today) : null;
  const due = daysSince === null || daysSince >= DUE_DAYS;
  const weights = checkins.filter((c) => c.weight_kg !== null);
  const waists = checkins.filter((c) => c.waist_cm !== null);

  return (
    <section className="card">
      <div className="section-head">
        <h2>Weekly check-in</h2>
        {data.state === "ready" && (
          <span className={`small ${due ? "accent" : "muted"}`}>
            {due
              ? "Due now"
              : `Next on ${new Date(new Date(`${last.checked_on}T00:00:00`).getTime() + DUE_DAYS * 86400000).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}`}
          </span>
        )}
      </div>
      {data.state === "loading" && <p className="muted">Loading…</p>}
      {data.state === "unavailable" && <p className="muted">Check-ins are unavailable right now.</p>}
      {data.state === "ready" && (
        <>
          <p className="muted small">
            Once a week, same morning routine: take front, side and back photos in the same light and pose, and save them to your private album in
            Apple Photos. Log the numbers here; the photos never leave your phone.
          </p>
          {weights.length > 1 && <Trend checkins={weights} field="weight_kg" unit="kg" name="Weight" />}
          {waists.length > 1 && <Trend checkins={waists} field="waist_cm" unit="cm" name="Waist" />}
          {due ? (
            <CheckInForm today={today} onSaved={refresh} />
          ) : (
            <details>
              <summary>Log another check-in</summary>
              <CheckInForm today={today} onSaved={refresh} />
            </details>
          )}
          {checkins.length > 0 && (
            <details>
              <summary>History</summary>
              <ul className="rows">
                {checkins.map((c, index) => {
                  const weightChange = change(checkins, index, "weight_kg");
                  const waistChange = change(checkins, index, "waist_cm");
                  return (
                    <li key={c.id}>
                      <span className="stack">
                        <span>{shortDate(c.checked_on)}</span>
                        <span className="muted small">{[c.photos_taken ? "Photos taken" : "No photos", c.notes].filter(Boolean).join(" · ")}</span>
                      </span>
                      <span className="change">
                        {c.weight_kg !== null && (
                          <>
                            {c.weight_kg} kg{weightChange && <span className="muted small"> {weightChange}</span>}
                          </>
                        )}
                        {c.weight_kg !== null && c.waist_cm !== null && <br />}
                        {c.waist_cm !== null && (
                          <>
                            {c.waist_cm} cm{waistChange && <span className="muted small"> {waistChange}</span>}
                          </>
                        )}
                        <br />
                        <button type="button" className="link" onClick={() => remove(c)}>
                          Delete
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

// One measurement across check-ins, oldest first. Weight and waist are separate charts: different units.
function Trend({ checkins, field, unit, name }: { checkins: CheckIn[]; field: "weight_kg" | "waist_cm"; unit: string; name: string }) {
  const oldestFirst = [...checkins].reverse();
  const first = oldestFirst[0];
  const last = oldestFirst[oldestFirst.length - 1];
  const change = signed(last[field]! - first[field]!);
  const long = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  const average = (offset: number) => checkins.slice(offset, offset + 4).reduce((sum, c) => sum + c[field]!, 0) / 4;
  return (
    <>
      {checkins.length >= 4 && (
        <p className="small muted">
          Last 4 check-ins · {average(0).toFixed(1)} {unit} average
          {checkins.length >= 8 && ` · ${signed(average(0) - average(4))} ${unit} vs previous 4`}
        </p>
      )}
      <LineChart
        label={`${name} at each check-in`}
        summary={`${name}: ${last[field]} ${unit}, ${change} ${unit} since ${shortDate(first.checked_on)}`}
        points={oldestFirst.map((c) => ({ value: c[field]!, readout: `${long(c.checked_on)} · ${c[field]} ${unit}` }))}
        start={shortDate(first.checked_on)}
        end={shortDate(last.checked_on)}
        height={120}
        table={{ head: ["Check-in", name], rows: oldestFirst.map((c) => [long(c.checked_on), `${c[field]} ${unit}`]) }}
      />
    </>
  );
}

function CheckInForm({ today, onSaved }: { today: string; onSaved: () => void }) {
  const [checkedOn, setCheckedOn] = useState(today);
  const [weight, setWeight] = useState("");
  const [waist, setWaist] = useState("");
  const [photos, setPhotos] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const response = await fetch("/v1/body/checkins", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          checked_on: checkedOn,
          weight_kg: weight ? Number(weight) : null,
          waist_cm: waist ? Number(waist) : null,
          photos_taken: photos,
          notes: notes || null,
        }),
      });
      if (response.ok) {
        setWeight("");
        setWaist("");
        setPhotos(false);
        setNotes("");
        onSaved();
      } else {
        const body = await response.json().catch(() => ({}));
        setError(body.message ?? "Could not save the check-in.");
      }
    } catch {
      setError("Could not save the check-in.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="stack" onSubmit={submit}>
      <div className="row even">
        <label className="stack">
          <span className="label">Weight (kg)</span>
          <input inputMode="decimal" placeholder="e.g. 72.4" value={weight} onChange={(e) => setWeight(e.target.value)} />
        </label>
        <label className="stack">
          <span className="label">Waist (cm)</span>
          <input inputMode="decimal" placeholder="at the navel" value={waist} onChange={(e) => setWaist(e.target.value)} />
        </label>
      </div>
      <label className="check">
        <input type="checkbox" checked={photos} onChange={(e) => setPhotos(e.target.checked)} />
        <span>Took front, side and back photos (they stay in Apple Photos)</span>
      </label>
      <div className="row">
        <input aria-label="Date" type="date" value={checkedOn} max={today} onChange={(e) => setCheckedOn(e.target.value)} required />
        <input
          aria-label="Notes"
          placeholder="How training feels (optional)"
          value={notes}
          maxLength={500}
          onChange={(e) => setNotes(e.target.value)}
        />
      </div>
      <button type="submit" disabled={saving}>
        {saving ? "Saving…" : "Save check-in"}
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
