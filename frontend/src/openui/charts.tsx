import { useId, useState } from "react";
import { SeverityMark } from "../components/Icons";
import { useFocus } from "../lib/focus";
import type { Severity } from "../lib/api";

type Row = Record<string, unknown>;
const num = (v: unknown) => (Number.isFinite(Number(v)) ? Number(v) : 0);
const W = 520, H = 200, L = 34, B = 24, T = 14;

function scale(values: number[]) {
  const top = Math.max(...values, 1);
  const step = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 5000].find((s) => top / s <= 4) ?? Math.ceil(top / 4);
  const max = Math.ceil(top / step) * step;
  return { max, ticks: Array.from({ length: max / step + 1 }, (_, i) => i * step), y: (v: number) => H - B - (v / max) * (H - B - T) };
}

/**
 * What clicking a mark does, decided by what the chart is about: an hour or a place opens the matching
 * frames, a severity opens those alerts, and anything tied to a frame goes to that frame.
 */
function useDrill() {
  const focus = useFocus();
  return (row: Row, label?: string): (() => void) | undefined => {
    const value = label ? String(row[label]) : "";
    if (label === "hour") return () => focus.search({ from: `${value}:00`, to: `${value}:59` });
    if (label === "severity") return () => { focus.setSeverity(value as Severity); focus.openTab("Alerts"); };
    if (label === "place" && row.zone) return () => focus.search({ zone: String(row.zone) });
    if (typeof row.frame === "number") return () => focus.goTo(row.frame as number, (row.entity as string) ?? null);
    return undefined;
  };
}

function Table({ rows, columns }: { rows: Row[]; columns: string[] }) {
  return <details><summary>Show as a table</summary><DataTable rows={rows} columns={columns} /></details>;
}

export function DataTable({ rows, columns }: { rows: Row[]; columns: string[] }) {
  const drill = useDrill();
  const [sort, setSort] = useState<{ by: string; down: boolean } | null>(null);
  const sorted = sort ? [...rows].sort((a, b) => {
    const [x, y] = [a[sort.by], b[sort.by]];
    const order = sort.by === "severity" ? RANK.indexOf(String(x)) - RANK.indexOf(String(y)) : typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""));
    return sort.down ? -order : order;
  }) : rows;
  return (
    <div className="table"><table>
      <thead><tr>{columns.map((c) => (
        <th key={c} scope="col" aria-sort={sort?.by === c ? (sort.down ? "descending" : "ascending") : undefined} className={typeof rows[0]?.[c] === "number" ? "number" : ""}>
          <button onClick={() => setSort(sort?.by === c ? (sort.down ? null : { by: c, down: true }) : { by: c, down: false })}>{(c.charAt(0).toUpperCase() + c.slice(1)).replaceAll("_", " ")}</button></th>))}</tr></thead>
      <tbody>{sorted.map((r, i) => {
        const open = drill(r);
        return <tr key={i} className={open ? "link" : ""} onClick={open}>{columns.map((c, k) => (
          <td key={c} className={typeof r[c] === "number" ? "number" : ""}>{k === 0 && open ? <button onClick={(e) => { e.stopPropagation(); open(); }}>{String(r[c] ?? "")}</button>
            : c === "severity" ? <span className="with-mark"><SeverityMark severity={String(r[c]) as Severity} size={10} />{String(r[c])}</span> : String(r[c] ?? "")}</td>))}</tr>;
      })}</tbody>
    </table></div>
  );
}
const RANK = ["low", "medium", "high", "critical"];

export function Bars({ title, rows, label, value }: { title: string; rows: Row[]; label: string; value: string }) {
  const drill = useDrill();
  const [hover, setHover] = useState<number | null>(null);
  // Long names read better lying down; short ones such as hours stand up.
  const flat = rows.some((r) => String(r[label]).length > 4);
  const { max, ticks, y } = scale(rows.map((r) => num(r[value])));
  const slot = (W - L) / Math.max(rows.length, 1);
  const wide = Math.min(24, slot - 2);
  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      {!rows.length ? <p className="quiet">No data yet.</p> : flat ? (
        <div className="hbars">{rows.map((r, i) => (
          <button key={i} disabled={!drill(r, label) || !num(r[value])} onClick={drill(r, label)}><span className="with-mark">{label === "severity" && <SeverityMark severity={String(r[label]) as Severity} size={10} />}{String(r[label])}</span><div><i className={label === "severity" ? String(r[label]) : ""} style={{ width: `${(num(r[value]) / max) * 100}%` }} /></div><b>{String(r[value])}</b></button>
        ))}</div>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => <g key={t} className="grid"><line x1={L} x2={W} y1={y(t)} y2={y(t)} /><text x={L - 6} y={y(t) + 4} textAnchor="end">{t}</text></g>)}
          {rows.map((r, i) => {
            const x = L + i * slot + (slot - wide) / 2, top = y(num(r[value])), base = y(0), rr = Math.min(4, base - top);
            return (
              <g key={i} className={base > top && drill(r, label) ? "link" : ""} onMouseEnter={() => setHover(i)} onClick={base > top ? drill(r, label) : undefined}>
                <rect x={L + i * slot} y={T} width={slot} height={H - B - T} fill="transparent" />
                {base > top && <path className={`bar ${hover === i ? "on" : ""}`} d={`M${x} ${base}V${top + rr}q0-${rr} ${rr}-${rr}h${wide - 2 * rr}q${rr} 0 ${rr} ${rr}V${base}z`} />}
                {(rows.length <= 12 || i % 3 === 0) && <text className="tick" x={x + wide / 2} y={H - 7} textAnchor="middle">{String(r[label])}</text>}
                {hover === i && <text className="value" x={x + wide / 2} y={top - 4} textAnchor="middle">{String(r[value])}</text>}
              </g>
            );
          })}
        </svg>
      )}
      {rows.length > 0 && !flat && <Table rows={rows} columns={[label, value]} />}
    </figure>
  );
}

export function Line({ title, rows, label, value }: { title: string; rows: Row[]; label: string; value: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const id = useId();
  const { ticks, y } = scale(rows.map((r) => num(r[value])));
  const x = (i: number) => L + (i / Math.max(rows.length - 1, 1)) * (W - L - 8);
  const at = hover !== null ? rows[hover] : null;
  return (
    <figure className="chart">
      <figcaption id={id}>{title}</figcaption>
      {rows.length < 2 ? <p className="quiet">No data yet.</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={id} onMouseLeave={() => setHover(null)}
          onMouseMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setHover(Math.max(0, Math.min(rows.length - 1, Math.round((((e.clientX - r.left) / r.width) * W - L) / (W - L - 8) * (rows.length - 1))))); }}>
          {ticks.map((t) => <g key={t} className="grid"><line x1={L} x2={W} y1={y(t)} y2={y(t)} /><text x={L - 6} y={y(t) + 4} textAnchor="end">{t}</text></g>)}
          <polyline className="line" points={rows.map((r, i) => `${x(i)},${y(num(r[value]))}`).join(" ")} />
          {[0, Math.floor(rows.length / 2), rows.length - 1].map((i, k) => <text key={k} className="tick" x={x(i)} y={H - 7} textAnchor={["start", "middle", "end"][k] as "start"}>{String(rows[i][label])}</text>)}
          {at && hover !== null && <g><line className="cross" x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} /><circle className="point" cx={x(hover)} cy={y(num(at[value]))} r={4} />
            <text className="value" x={x(hover)} y={T - 2} textAnchor={hover > rows.length * 0.8 ? "end" : hover < rows.length * 0.2 ? "start" : "middle"}>{String(at[label])}: {String(at[value])}</text></g>}
        </svg>
      )}
      {rows.length > 1 && <Table rows={rows} columns={[label, value]} />}
    </figure>
  );
}
