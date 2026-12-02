import { useState } from "react";

export interface ForestRow {
  label: string;
  estimate: number;
  low: number;
  high: number;
  detail?: string;
  flag?: boolean;   // e.g. subgroup made worse
}

/** Point estimate with a 95% interval per row, on one shared axis with zero marked. */
export function ForestPlot({ rows, format }: { rows: ForestRow[]; format: (v: number) => string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, labelW = 170, right = 16, rowH = 32, top = 8, axisH = 26;
  const H = top + rows.length * rowH + axisH;
  const lo = Math.min(0, ...rows.map((r) => r.low));
  const hi = Math.max(0, ...rows.map((r) => r.high));
  const pad = (hi - lo) * 0.08 || 0.01;
  const [a, b] = [lo - pad, hi + pad];
  const x = (v: number) => labelW + ((v - a) / (b - a)) * (W - labelW - right);
  const ticks = niceTicks(a, b, 5);

  return (
    <div className="forest viz-root">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img"
        aria-label={rows.map((r) => `${r.label}: ${format(r.estimate)} (95% CI ${format(r.low)} to ${format(r.high)})`).join("; ")}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={top} y2={H - axisH} stroke="var(--grid)" />
            <text x={x(t)} y={H - 8} textAnchor="middle" className="tick">{format(t)}</text>
          </g>
        ))}
        <line x1={x(0)} x2={x(0)} y1={top - 4} y2={H - axisH} stroke="var(--axis-strong)" strokeWidth={1.5} />
        {rows.map((r, i) => {
          const cy = top + i * rowH + rowH / 2;
          const on = hover === i;
          return (
            <g key={r.label + i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={0} y={cy - rowH / 2} width={W} height={rowH} fill={on ? "var(--hover)" : "transparent"} />
              <text x={labelW - 12} y={cy + 4} textAnchor="end" className="label">{r.flag ? "⚠ " : ""}{r.label}</text>
              <line x1={x(r.low)} x2={x(r.high)} y1={cy} y2={cy} stroke="var(--series-1)" strokeWidth={2} strokeLinecap="round" />
              <circle cx={x(r.estimate)} cy={cy} r={5} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <div className="forest-tip" role="status">
          <b>{rows[hover].label}</b>: {format(rows[hover].estimate)} (95% CI {format(rows[hover].low)} to {format(rows[hover].high)})
          {rows[hover].detail && <div className="muted small">{rows[hover].detail}</div>}
        </div>
      )}
    </div>
  );
}

function niceTicks(a: number, b: number, n: number): number[] {
  const step0 = (b - a) / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) ?? step0;
  const out: number[] = [];
  for (let t = Math.ceil(a / step) * step; t <= b + 1e-12; t += step) out.push(Number(t.toFixed(10)));
  return out;
}
