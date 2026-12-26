import type { Frame, Site } from "../lib/api";
import { api } from "../lib/api";
import { clock, footprint, nameOf } from "../lib/format";

export function Camera({ frame }: { frame: Frame | null }) {
  if (!frame) return <div className="camera empty"><p>The first frame will appear here.</p></div>;
  return (
    <figure className="camera">
      <div className="picture">
        {frame.has_image
          ? <img src={api.image(frame.mission, frame.index)} alt={frame.caption} />
          : <p className="no-image">This frame arrived as text only.</p>}
        {frame.detections.map((d, i) => d.box && (
          <div key={i} className={`box ${d.category}`} style={{
            left: `${d.box.x1 * 100}%`, top: `${d.box.y1 * 100}%`, width: `${(d.box.x2 - d.box.x1) * 100}%`, height: `${(d.box.y2 - d.box.y1) * 100}%` }}>
            <span className={d.box.y1 < 0.08 ? "below" : ""}>{nameOf(d)}</span>
          </div>
        ))}
      </div>
      <figcaption>
        <strong>{clock(frame.ts, true)}</strong>
        <span>{frame.caption.charAt(0).toUpperCase() + frame.caption.slice(1)}</span>
        <small>Frame {frame.index}, read by {{ text: "the text reader", mirage: "Mirage", vlm: "the vision model", "mirage+vlm": "Mirage and the vision model", motion: "movement detection" }[frame.provider] ?? frame.provider}</small>
        {frame.degraded && <small className="warn">{frame.degraded}</small>}
      </figcaption>
    </figure>
  );
}

export function Plan({ site, frame, trail }: { site: Site; frame: Frame | null; trail: Frame[] }) {
  const [w, h] = site.size_m;
  const y = (v: number) => h - v;
  const points = (poly: [number, number][]) => poly.map(([px, py]) => `${px},${y(py)}`).join(" ");
  const t = frame?.telemetry ?? null;
  const view = t && footprint(t, site.camera.hfov_deg, site.camera.aspect);
  return (
    <figure className="plan">
      <svg viewBox={`-3 -3 ${w + 6} ${h + 6}`} role="img" aria-label={`Plan of ${site.name}`}>
        {[...site.zones].reverse().map((z) => (
          <g key={z.id} id={z.id} className={`zone ${z.kind}`}>
            <polygon points={points(z.polygon)} />
            <text x={Math.min(...z.polygon.map((p) => p[0])) + 2} y={y(Math.max(...z.polygon.map((p) => p[1]))) + 5}>{z.name}</text>
          </g>
        ))}
        {view && <polygon className="view" points={points(view)} />}
        {trail.flatMap((f) => f.detections.map((d, i) => d.world && <circle key={`${f.index}-${i}`} className={`trail ${d.category}`} cx={d.world[0]} cy={y(d.world[1])} r={0.7} />))}
        {frame?.detections.map((d, i) => d.world && (
          <circle key={i} className={`dot ${d.category}`} cx={d.world[0]} cy={y(d.world[1])} r={1.9}><title>{nameOf(d)}</title></circle>
        ))}
        {t && <path className="drone" d="M0-3.4 2.6 2.8 0 1.5-2.6 2.8z" transform={`translate(${t.x} ${y(t.y)}) rotate(${t.heading_deg})`} />}
      </svg>
      {t
        ? <dl><div><dt>Battery</dt><dd className={t.battery_pct < 25 ? "warn" : ""}>{Math.round(t.battery_pct)}%</dd></div><div><dt>Altitude</dt><dd>{Math.round(t.alt_m)} m</dd></div>
            <div><dt>Link</dt><dd>{Math.round(t.link_pct)}%</dd></div></dl>
        : <p className="quiet">{frame ? "No telemetry came with this footage, so positions are unknown." : ""}</p>}
    </figure>
  );
}
