import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Alert, type Entity, type Frame } from "../lib/api";
import { useFocus } from "../lib/focus";
import { capital, clock } from "../lib/format";
import { laneOf, type Flight, type Run } from "../lib/tracks";
import { SeverityMark } from "./Icons";

const LANES = ["People", "Vehicles", "Other"];
/** Fixed heights in pixels: the flight labels, the alert lane, and the smallest battery lane. */
const HEAD = 24, ALERTS = 28, BATTERY = 38, PAD = 11;

/**
 * Every flight end to end, with who was in view and when. Time in the dock is left out.
 * Drag to scrub, scroll to zoom, click a bar to follow that object.
 */
export function Timeline({ frames, flights, runs, alerts, entities, total, current, onSeek }: {
  frames: Frame[]; flights: Flight[]; runs: Run[]; alerts: Alert[]; entities: Entity[]; total: number; current: number | null; onSeek: (index: number) => void;
}) {
  const { entity, setEntity, zone, goTo } = useFocus();
  const track = useRef<HTMLDivElement>(null);
  const span = Math.max(total, frames.length, 1);
  const [range, setRange] = useState<[number, number] | null>(null); // null shows everything
  const [hover, setHover] = useState<number | null>(null);
  const [from, to] = range ?? [1, span + 1];
  const x = (index: number) => ((index - from) / (to - from)) * 100;
  const last = frames.length ? frames[frames.length - 1].index : 1;

  const indexAt = useCallback((clientX: number) => {
    const r = track.current!.getBoundingClientRect();
    return Math.max(1, Math.min(last, Math.floor(from + ((clientX - r.left) / r.width) * (to - from))));
  }, [from, to, last]);

  // React listens to wheel events passively, which would let the page scroll while zooming.
  useEffect(() => {
    const el = track.current!;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect(), share = (e.clientX - r.left) / r.width;
      const sideways = Math.abs(e.deltaX) > Math.abs(e.deltaY);
      const size = Math.min(span, Math.max(12, (to - from) * (sideways ? 1 : Math.exp(e.deltaY * 0.0015))));
      const anchor = sideways ? from + (e.deltaX / r.width) * size : from + share * (to - from) - share * size;
      const start = Math.max(1, Math.min(span + 1 - size, anchor));
      setRange(size >= span ? null : [start, start + size]);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [from, to, span]);
  useEffect(() => setRange(null), [frames[0]?.mission]);
  // When zoomed in, keep the playhead in view.
  useEffect(() => {
    if (!range || current === null || (current >= range[0] && current < range[1])) return;
    const size = range[1] - range[0], start = Math.max(1, Math.min(span + 1 - size, current - size * 0.1));
    setRange([start, start + size]);
  }, [current]); // eslint-disable-line react-hooks/exhaustive-deps

  // Rows grow to use whatever height the window has left.
  const [height, setHeight] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => setHeight(e.contentRect.height));
    watch.observe(track.current!);
    return () => watch.disconnect();
  }, []);
  const depth = useMemo(() => Object.fromEntries(LANES.map((l) => [l, Math.max(1, ...runs.filter((r) => laneOf(r.category) === l).map((r) => r.row + 1))])), [runs]);
  const rows = LANES.reduce((n, l) => n + depth[l], 0);
  const row = Math.max(12, Math.min(28, (height - HEAD - ALERTS - BATTERY - PAD * LANES.length) / rows));
  const lane = (l: string) => PAD + row * depth[l];
  const batteryHeight = Math.max(BATTERY, Math.min(96, height - HEAD - ALERTS - LANES.reduce((n, l) => n + lane(l), 0)));

  const names = useMemo(() => new Map(entities.map((e) => [e.id, e.name])), [entities]);
  const battery = useMemo(() => {
    const known = frames.filter((f) => f.telemetry);
    return flights.map((fl) => known.filter((f) => f.index >= fl.first && f.index <= fl.last).map((f) => [f.index + 0.5, f.telemetry!.battery_pct] as const));
  }, [frames, flights]);
  const preview = hover !== null ? frames.find((f) => f.index === hover) : undefined;
  const now = frames.find((f) => f.index === current);

  const drag = (e: React.PointerEvent) => {
    if (!frames.length || (e.target as HTMLElement).closest("button")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    onSeek(indexAt(e.clientX));
  };

  return (
    <section className="timeline" aria-label="Timeline">
      <div className="lane-names" aria-hidden="true"><span className="flights-name">{range && <button onClick={() => setRange(null)}>Show all</button>}</span><span>Alerts</span>{LANES.map((l) => <span key={l} style={{ height: lane(l) }}>{l}</span>)}<span style={{ height: batteryHeight }}>Battery</span></div>
      <div ref={track} className="track" role="slider" tabIndex={0} aria-label="Position in the footage" aria-valuemin={1} aria-valuemax={last} aria-valuenow={current ?? 1}
        aria-valuetext={now ? `${clock(now.ts, true)}, ${now.caption}` : "No footage yet"}
        onPointerDown={drag} onPointerMove={(e) => { if (!frames.length) return; const i = indexAt(e.clientX); setHover(i); if (e.buttons === 1 && e.currentTarget.hasPointerCapture(e.pointerId)) onSeek(i); }} onPointerLeave={() => setHover(null)}>
        <div className="clip">
          <div className="lane flights">{flights.filter((f) => x(f.last + 1) > 0).map((f) => (
            <button key={f.first} className="flight" style={{ left: `${Math.max(0, x(f.first))}%`, width: `calc(${Math.max(0, x(f.last + 1) - Math.max(0, x(f.first)))}% - 2px)` }} title="Zoom to this flight"
              onClick={() => { setRange([f.first, Math.max(f.last + 1, f.first + 12)]); onSeek(f.first); }}>{clock(f.start)}</button>
          ))}</div>
          <div className="lane alert-lane">{alerts.map((a) => (
            <button key={a.id} className={zone && a.zone !== zone ? "dim" : ""} style={{ left: `${x(a.frame + 0.5)}%` }} onClick={() => goTo(a.frame, a.entity_id)} title={a.text}><SeverityMark severity={a.severity} size={13} /></button>
          ))}</div>
          {LANES.map((l) => (
            <div key={l} className="lane" style={{ height: lane(l) }}>{runs.filter((r) => laneOf(r.category) === l).map((r) => (
              <button key={`${r.entity}-${r.first}`} className={`run ${r.category} ${entity && r.entity !== entity ? "dim" : ""}`} title={names.get(r.entity) ?? capital(r.name)} tabIndex={-1}
                style={{ left: `${x(r.first)}%`, width: `max(3px, calc(${x(r.last + 1) - x(r.first)}% - 1px))`, top: 5 + r.row * row, height: row - 2 }}
                onClick={(e) => { onSeek(indexAt(e.clientX)); setEntity(r.entity === entity ? null : r.entity); }} />
            ))}</div>
          ))}
          <svg className="lane battery" style={{ height: batteryHeight }} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {battery.map((b, i) => <polyline key={i} className={b.some(([, v]) => v < 25) ? "caution" : ""} points={b.map(([index, v]) => `${x(index)},${100 - v}`).join(" ")} />)}
          </svg>
          {current !== null && <div className="playhead" style={{ left: `${x(current + 0.5)}%` }} />}
          {hover !== null && <div className="hairline" style={{ left: `${x(hover + 0.5)}%` }} />}
        </div>
        {preview && (
          <div className="preview" style={{ left: `clamp(96px, ${x(preview.index + 0.5)}%, calc(100% - 96px))` }}>
            {preview.has_image && <img src={api.image(preview.mission, preview.index)} alt="" />}
            <p><b>{clock(preview.ts, true)}</b> {preview.caption}</p>
          </div>
        )}
      </div>
    </section>
  );
}
