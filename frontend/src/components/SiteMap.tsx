import { useMemo, useState } from "react";
import type { Alert, Frame, Site } from "../lib/api";
import { useFocus } from "../lib/focus";
import { footprint, nameOf } from "../lib/format";
import type { Path } from "../lib/tracks";
import { Paths } from "./Icons";

export function SiteMap({ site, frame, paths, alerts }: { site: Site; frame: Frame | null; paths: Path[]; alerts: Alert[] }) {
  const { entity, setEntity, zone, setZone } = useFocus();
  const [all, setAll] = useState(false);
  const [w, h] = site.size_m;
  const y = (v: number) => h - v; // north is up
  const points = (list: [number, number][]) => list.map(([a, b]) => `${a.toFixed(1)},${y(b).toFixed(1)}`).join(" ");
  const t = frame?.telemetry ?? null;
  const view = t && footprint(t, site.camera.hfov_deg, site.camera.aspect);
  const counts = useMemo(() => alerts.reduce<Record<string, number>>((n, a) => (a.zone ? { ...n, [a.zone]: (n[a.zone] ?? 0) + 1 } : n), {}), [alerts]);
  const shown = paths.filter((p) => (entity ? p.entity === entity : all) && p.points.length > 1);

  return (
    <figure className="map">
      <svg viewBox={`-2 -2 ${w + 4} ${h + 4}`} role="group" aria-label={`Map of ${site.name}`}>
        <defs><pattern id="hatch" width="3" height="3" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="3" fill="#3f4547" /><path d="M0 0v3" stroke="#6d7578" strokeWidth=".9" /></pattern></defs>
        <rect x="-2" y="-2" width={w + 4} height={h + 4} fill="transparent" onClick={() => { setZone(null); setEntity(null); }} />
        {[...site.zones].reverse().map((z) => {
          const x = Math.min(...z.polygon.map((p) => p[0])), top = Math.max(...z.polygon.map((p) => p[1]));
          const choose = () => setZone(zone === z.id ? null : z.id);
          return (
            <g key={z.id} className={`zone ${z.kind} ${zone === z.id ? "chosen" : ""}`} role="button" tabIndex={0} aria-pressed={zone === z.id}
              aria-label={`${z.name}, ${counts[z.id] ?? 0} alerts${z.kind === "restricted" ? ", restricted" : ""}`} onClick={choose} onKeyDown={(e) => { if (e.key === "Enter") choose(); }}>
              <polygon points={points(z.polygon)} />
              <text x={x + 1.8} y={y(top) + 5.4}>{z.name}{counts[z.id] ? <tspan className="count" dx="1.6">{counts[z.id]}</tspan> : null}</text>
            </g>
          );
        })}
        {view && <polygon className="view" points={points(view)} />}
        {shown.map((p, i) => <polyline key={i} className={`path ${p.category}`} points={points(p.points)} />)}
        {frame?.detections.map((d, i) => d.world && (
          <circle key={i} className={`dot ${d.category} ${entity && d.entity_id === entity ? "chosen" : ""}`} cx={d.world[0]} cy={y(d.world[1])} r={2.1} onClick={() => setEntity(d.entity_id === entity ? null : d.entity_id)}><title>{nameOf(d)}</title></circle>
        ))}
        {t && <path className="drone" d="M0-4 3 3.2 0 1.7-3 3.2z" transform={`translate(${t.x} ${y(t.y)}) rotate(${t.heading_deg})`}><title>Drone</title></path>}
      </svg>
      <figcaption>
        {t ? <dl>
          <div className={t.battery_pct < 25 ? "caution" : ""}><dt>Battery</dt><dd>{Math.round(t.battery_pct)}%</dd></div>
          <div><dt>Altitude</dt><dd>{Math.round(t.alt_m)} m</dd></div>
          <div className={t.link_pct < 30 ? "caution" : ""}><dt>Link</dt><dd>{Math.round(t.link_pct)}%</dd></div>
        </dl> : <small>{frame ? "No telemetry with this footage, so positions are unknown." : ""}</small>}
        <button className="tool" aria-pressed={all} onClick={() => setAll(!all)} title="Show everyone's movements"><Paths /><span className="sr">All movements</span></button>
      </figcaption>
      {frame && <section className="in-view"><h2>In view</h2>
        {frame.detections.length ? <ul>{frame.detections.map((d, i) => (
          <li key={d.track_id ?? i}><button disabled={!d.entity_id} aria-pressed={entity !== null && d.entity_id === entity} onClick={() => setEntity(d.entity_id === entity ? null : d.entity_id)}>
            <i className={`swatch ${d.category}`} /><span>{nameOf(d)}</span><small>{[d.activity, site.zones.find((z) => z.id === d.zone)?.name].filter(Boolean).join(", ")}</small></button></li>))}</ul>
          : <p className="muted">Nobody and nothing of interest.</p>}
      </section>}
    </figure>
  );
}
