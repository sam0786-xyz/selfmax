"use client";

import { useEffect, useRef, useState } from "react";

// Small SVG charts drawn at their real width: thin marks, a solid hairline grid, text in text
// colours. Every full chart has a readout line that follows the pointer or the arrow keys and a
// "Show numbers" table, so no value is reachable only by hovering.

export type Table = { head: string[]; rows: string[][] };

const PAD = { left: 40, right: 12, top: 10, bottom: 24 };

// A clean tick step: 1, 2 or 5 times a power of ten.
function niceStep(max: number, count: number): number {
  const raw = Math.max(max, 1) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) as number;
}

// One style per axis: compact (5K) when the axis reaches 10,000, in full below that, and one
// decimal on every tick when any tick needs it (72.5, 73.0, not 72.5, 73).
function tickLabel(n: number, top: number, ticks: number[]): string {
  if (top >= 10000) return n ? `${Math.round(n / 1000)}K` : "0";
  return ticks.every(Number.isInteger) ? n.toLocaleString("en-IN") : n.toFixed(1);
}

function useWidth<T extends Element>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

// Ticks from a floor to a ceiling, both on the step.
function axis(min: number, max: number, count = 3) {
  const step = niceStep(max - min || Math.abs(max) || 1, count);
  const low = Math.floor(min / step) * step;
  const high = Math.max(Math.ceil(max / step) * step, low + step);
  const ticks = [];
  for (let v = low; v <= high + step / 2; v += step) ticks.push(Math.round(v * 100) / 100);
  return { low, high, ticks };
}

function Frame({
  summary,
  readout,
  label,
  table,
  children,
  svgRef,
  height,
  onKey,
  onLeave,
  onMove,
}: {
  summary: string;
  readout: string | null;
  label: string;
  table: Table;
  children: React.ReactNode;
  svgRef: React.RefObject<SVGSVGElement | null>;
  height: number;
  onKey: (event: React.KeyboardEvent) => void;
  onLeave: () => void;
  onMove: (event: React.PointerEvent) => void;
}) {
  return (
    <div className="chart-frame">
      <p className="readout" aria-live="polite">
        {readout ?? summary}
      </p>
      <svg
        ref={svgRef}
        className="chart"
        style={{ height }}
        role="img"
        aria-label={`${label}: ${summary}. Use the arrow keys to read each value.`}
        tabIndex={0}
        onPointerMove={onMove}
        onPointerLeave={onLeave}
        onBlur={onLeave}
        onKeyDown={onKey}
      >
        {children}
      </svg>
      <details className="numbers">
        <summary>Show numbers</summary>
        <table>
          <thead>
            <tr>
              {table.head.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

// Pointer and arrow keys pick the nearest index; leaving clears it.
function useTrack(count: number, xOf: (i: number) => number, svgRef: React.RefObject<SVGSVGElement | null>) {
  const [index, setIndex] = useState<number | null>(null);
  const clamp = (i: number) => Math.max(0, Math.min(count - 1, i));
  return {
    index,
    onMove(event: React.PointerEvent) {
      const box = svgRef.current?.getBoundingClientRect();
      if (!box || count === 0) return;
      const x = event.clientX - box.left;
      let best = 0;
      for (let i = 1; i < count; i++) if (Math.abs(xOf(i) - x) < Math.abs(xOf(best) - x)) best = i;
      setIndex(best);
    },
    onLeave: () => setIndex(null),
    onKey(event: React.KeyboardEvent) {
      if (event.key === "ArrowLeft") setIndex(clamp((index ?? count) - 1));
      else if (event.key === "ArrowRight") setIndex(clamp((index ?? -1) + 1));
      else if (event.key === "Escape") setIndex(null);
      else return;
      event.preventDefault();
    },
  };
}

export type LinePoint = { value: number; readout: string };

// One series over evenly spaced sessions or days, with an optional reference line.
export function LineChart({
  points,
  label,
  summary,
  table,
  start,
  end,
  reference,
  height = 140,
  zero = false,
  domain,
  marks,
}: {
  points: LinePoint[];
  label: string;
  summary: string;
  table: Table;
  start: string;
  end: string;
  reference?: number | null;
  height?: number;
  zero?: boolean; // start the axis at zero (amounts); otherwise fit the data (weights)
  domain?: [number, number]; // a fixed scale with a tick per whole number (ratings)
  marks?: boolean[]; // points drawn as an open ring, named by the caller's legend
}) {
  const [svgRef, width] = useWidth<SVGSVGElement>();
  const plotW = Math.max(width - PAD.left - PAD.right, 1);
  const plotH = height - PAD.top - PAD.bottom;
  const values = [...points.map((p) => p.value), ...(reference != null ? [reference] : [])];
  const min = zero ? 0 : Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min;
  const { low, high, ticks } = domain
    ? { low: domain[0], high: domain[1], ticks: Array.from({ length: domain[1] - domain[0] + 1 }, (_, i) => domain[0] + i) }
    : axis(zero ? 0 : min - spread * 0.15, max + (zero ? 0 : spread * 0.15) || max + 1);
  const x = (i: number) => PAD.left + (points.length === 1 ? plotW / 2 : (i / (points.length - 1)) * plotW);
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * plotH;
  const track = useTrack(points.length, x, svgRef);
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  const last = points.length - 1;
  const at = track.index;

  return (
    <Frame
      summary={summary}
      readout={at != null ? points[at].readout : null}
      label={label}
      table={table}
      svgRef={svgRef}
      height={height}
      {...track}
    >
      {width > 0 && (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
                {tickLabel(t, high, ticks)}
              </text>
            </g>
          ))}
          <text className="tick" x={PAD.left} y={height - 6}>
            {start}
          </text>
          <text className="tick" x={width - PAD.right} y={height - 6} textAnchor="end">
            {end}
          </text>
          {reference != null && <line className="reference" x1={PAD.left} x2={width - PAD.right} y1={y(reference)} y2={y(reference)} />}
          <path className="series" d={path} />
          {marks?.map((on, i) => on && <circle key={i} className="mark" cx={x(i)} cy={y(points[i].value)} r={5} />)}
          {at != null && <line className="cross" x1={x(at)} x2={x(at)} y1={PAD.top} y2={PAD.top + plotH} />}
          <circle className="dot" cx={x(at ?? last)} cy={y(points[at ?? last].value)} r={4} />
        </>
      )}
    </Frame>
  );
}

export type Bar = { value: number; readout: string };

// One bar per day from a zero baseline, with an optional target line.
export function BarChart({
  bars,
  label,
  summary,
  table,
  start,
  end,
  target,
  height = 140,
}: {
  bars: Bar[];
  label: string;
  summary: string;
  table: Table;
  start: string;
  end: string;
  target?: number | null;
  height?: number;
}) {
  const [svgRef, width] = useWidth<SVGSVGElement>();
  const plotW = Math.max(width - PAD.left - PAD.right, 1);
  const plotH = height - PAD.top - PAD.bottom;
  const { high, ticks } = axis(0, Math.max(...bars.map((b) => b.value), target ?? 0, 1));
  const slot = plotW / bars.length;
  const barW = Math.min(24, slot - 4);
  const cx = (i: number) => PAD.left + slot * i + slot / 2;
  const y = (v: number) => PAD.top + (1 - v / high) * plotH;
  const track = useTrack(bars.length, cx, svgRef);

  return (
    <Frame
      summary={summary}
      readout={track.index != null ? bars[track.index].readout : null}
      label={label}
      table={table}
      svgRef={svgRef}
      height={height}
      {...track}
    >
      {width > 0 && (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
                {tickLabel(t, high, ticks)}
              </text>
            </g>
          ))}
          <text className="tick" x={cx(0)} y={height - 6} textAnchor="middle">
            {start}
          </text>
          <text className="tick" x={cx(bars.length - 1)} y={height - 6} textAnchor="middle">
            {end}
          </text>
          {bars.map((bar, i) => {
            if (bar.value <= 0) return null; // nothing to draw for an empty day
            const h = Math.max(y(0) - y(bar.value), 2);
            const r = Math.min(4, h, barW / 2);
            const left = cx(i) - barW / 2;
            const top = y(0) - h;
            // Rounded at the data end, square at the baseline.
            const d = `M${left},${y(0)}V${top + r}Q${left},${top} ${left + r},${top}H${left + barW - r}Q${left + barW},${top} ${left + barW},${top + r}V${y(0)}Z`;
            return <path key={i} className={`bar${track.index === i ? " on" : ""}`} d={d} />;
          })}
          {target != null && target > 0 && <line className="reference" x1={PAD.left} x2={width - PAD.right} y1={y(target)} y2={y(target)} />}
        </>
      )}
    </Frame>
  );
}

// A tile's trend: no axes or hover, as the tile's own text carries the value.
export function Sparkline({ values, height = 32 }: { values: number[]; height?: number }) {
  const [svgRef, width] = useWidth<SVGSVGElement>();
  const min = Math.min(...values);
  const max = Math.max(...values);
  const x = (i: number) => 4 + (i / (values.length - 1)) * (width - 8);
  const y = (v: number) => 4 + (1 - (max === min ? 0.5 : (v - min) / (max - min))) * (height - 8);
  const path = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  return (
    <svg ref={svgRef} className="sparkline" style={{ height }} aria-hidden="true">
      {width > 0 && values.length > 1 && (
        <>
          <path className="series" d={path} />
          <circle className="dot" cx={x(values.length - 1)} cy={y(values[values.length - 1])} r={3} />
        </>
      )}
    </svg>
  );
}

// A thin ring meter: the share of a target reached, capped at a full ring.
export function Ring({ value, target, label, size = 44 }: { value: number; target: number | null; label: string; size?: number }) {
  const stroke = 4;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const share = target ? Math.min(value / target, 1) : 0;
  return (
    <span className="ring" role="img" aria-label={target ? `${label}: ${Math.round(value)} of ${Math.round(target)}` : `${label}: ${Math.round(value)}`}>
      <svg width={size} height={size} aria-hidden="true">
        <circle className="ring-track" cx={size / 2} cy={size / 2} r={radius} strokeWidth={stroke} />
        {share > 0 && (
          <circle
            className="ring-fill"
            cx={size / 2}
            cy={size / 2}
            r={radius}
            strokeWidth={stroke}
            strokeDasharray={`${share * circumference} ${circumference}`}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        )}
      </svg>
      <span className="ring-label">{label}</span>
    </span>
  );
}

// One dot per day, filled when it happened; the label names what the row counts.
export function WeekDots({ days, label }: { days: { day: string; on: boolean }[]; label: string }) {
  const count = days.filter((d) => d.on).length;
  return (
    <span className="week-dots" role="img" aria-label={`${label}: ${count} of the last ${days.length} days`}>
      {days.map((d, i) => (
        <span key={i} className={`week-dot${d.on ? " on" : ""}`} aria-hidden="true">
          <i />
          <span>{d.day}</span>
        </span>
      ))}
    </span>
  );
}

// "M", "T", "W"… for the last 7 days ending today, oldest first.
export function lastSevenDays(today = new Date()): { date: string; day: string }[] {
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (6 - i));
    const iso = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    return { date: iso, day: d.toLocaleDateString("en-IN", { weekday: "narrow" }) };
  });
}

export type Cell = { level: number | null; readout: string }; // level 0 (none) to 3 (most); null: no data

// Rows of cells in one hue, stronger with level (a sequential scale, never a rainbow).
// One focusable grid: arrow keys move between cells, and the readout names the cell.
export function HeatGrid({
  rows,
  label,
  summary,
  table,
  start,
  end,
  legend,
}: {
  rows: { label: string; cells: Cell[] }[];
  label: string;
  summary: string;
  table: Table;
  start: string;
  end: string;
  legend: { level: number; name: string }[];
}) {
  const [at, setAt] = useState<[number, number] | null>(null);
  const columns = rows[0]?.cells.length ?? 0;
  const move = (dr: number, dc: number) => {
    const [r, c] = at ?? [0, columns - 1];
    setAt([Math.max(0, Math.min(rows.length - 1, r + dr)), Math.max(0, Math.min(columns - 1, c + dc))]);
  };
  function onKey(event: React.KeyboardEvent) {
    const moves: Record<string, [number, number]> = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
    if (event.key in moves) move(...moves[event.key]);
    else if (event.key === "Escape") setAt(null);
    else return;
    event.preventDefault();
  }
  return (
    <div className="chart-frame">
      <p className="readout" aria-live="polite">
        {at ? rows[at[0]].cells[at[1]].readout : summary}
      </p>
      <div
        className="heat"
        style={{ gridTemplateColumns: `auto repeat(${columns}, minmax(0, 22px))` }}
        role="img"
        aria-label={`${label}: ${summary}. Use the arrow keys to read each cell.`}
        tabIndex={0}
        onKeyDown={onKey}
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
      >
        {rows.map((row, r) => (
          <div key={r} className="heat-row">
            <span className="heat-label">{row.label}</span>
            {row.cells.map((cell, c) => (
              <span
                key={c}
                className={`heat-cell${cell.level === null ? " none" : ` l${cell.level}`}${at && at[0] === r && at[1] === c ? " on" : ""}`}
                onPointerEnter={() => setAt([r, c])}
              />
            ))}
          </div>
        ))}
        <span />
        <span className="heat-axis" style={{ gridColumn: `2 / span ${columns}` }}>
          <span>{start}</span>
          <span>{end}</span>
        </span>
      </div>
      <span className="legend heat-legend">
        {legend.map(({ level, name }) => (
          <span key={level}>
            <i className={`heat-cell l${level}`} /> {name}
          </span>
        ))}
      </span>
      <details className="numbers">
        <summary>Show numbers</summary>
        <table>
          <thead>
            <tr>
              {table.head.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

// Days as a calendar: one column per week, Monday at the top.
export function CalendarGrid({
  days,
  label,
  summary,
  table,
  start,
}: {
  days: { on: boolean; future: boolean; readout: string }[];
  label: string;
  summary: string;
  table: Table;
  start: string;
}) {
  const names = ["Mon", "", "Wed", "", "Fri", "", "Sun"];
  const rows = names.map((name, weekday) => ({
    label: name,
    cells: days
      .filter((_, i) => i % 7 === weekday)
      .map((d) => ({ level: d.future ? null : d.on ? 3 : 0, readout: d.future ? "" : d.readout })),
  }));
  return <HeatGrid rows={rows} label={label} summary={summary} table={table} start={start} end="This week" legend={[{ level: 0, name: "Rest" }, { level: 3, name: "Trained" }]} />;
}
