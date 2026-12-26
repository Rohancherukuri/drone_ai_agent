/** Turns frames into the shapes the timeline and map draw. */
import type { Frame } from "./api";

const DOCKED_MS = 5 * 60 * 1000;

export interface Flight { first: number; last: number; start: string }
/** One unbroken appearance of an object, in frame numbers. */
export interface Run { entity: string; name: string; category: string; first: number; last: number; row: number }
export interface Path { entity: string; category: string; points: [number, number][] }

/** A gap of five minutes means the drone went back to its dock. */
export function flightsOf(frames: Frame[]): Flight[] {
  const out: (Flight & { end: number })[] = [];
  for (const f of frames) {
    const t = Date.parse(f.ts), prev = out[out.length - 1];
    if (prev && t - prev.end <= DOCKED_MS) { prev.last = f.index; prev.end = t; } else out.push({ first: f.index, last: f.index, start: f.ts, end: t });
  }
  return out;
}

/** Appearances of each object. Overlapping ones in the same lane get their own row. */
export function runsOf(frames: Frame[], flights: Flight[]): Run[] {
  const starts = new Set(flights.map((f) => f.first));
  const open = new Map<string, Run>();
  const runs: Run[] = [];
  for (const f of frames) {
    if (starts.has(f.index)) open.clear();
    for (const d of f.detections) {
      if (!d.entity_id) continue;
      const run = open.get(d.entity_id);
      if (run && f.index - run.last <= 2) { run.last = f.index; continue; }
      const next: Run = { entity: d.entity_id, name: d.make_model ?? d.label, category: d.category, first: f.index, last: f.index, row: 0 };
      open.set(d.entity_id, next);
      runs.push(next);
    }
  }
  const lanes = new Map<string, number[]>();
  for (const r of runs) {
    const lane = laneOf(r.category), ends = lanes.get(lane) ?? [];
    const free = ends.findIndex((end) => end < r.first);
    r.row = free >= 0 ? free : ends.length;
    ends[r.row] = r.last;
    lanes.set(lane, ends);
  }
  return runs;
}

export const laneOf = (category: string) => (category === "person" ? "People" : category === "vehicle" ? "Vehicles" : "Other");

/** Ground paths, broken wherever the drone looked away. */
export function pathsOf(frames: Frame[]): Path[] {
  const open = new Map<string, { path: Path; at: number; index: number }>();
  const out: Path[] = [];
  for (const f of frames) {
    for (const d of f.detections) {
      if (!d.entity_id || !d.world) continue;
      const t = Date.parse(f.ts), prev = open.get(d.entity_id);
      if (prev && t - prev.at <= DOCKED_MS && f.index - prev.index <= 6) { prev.path.points.push(d.world); prev.at = t; prev.index = f.index; continue; }
      const path: Path = { entity: d.entity_id, category: d.category, points: [d.world] };
      out.push(path);
      open.set(d.entity_id, { path, at: t, index: f.index });
    }
  }
  return out;
}
