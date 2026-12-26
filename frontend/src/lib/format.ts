import type { Detection, Severity, Telemetry } from "./api";

let zone = "UTC";
/** All times are shown in the property's time zone, never the viewer's. */
export const setTimezone = (tz: string) => { zone = tz; };
export const clock = (ts: string, seconds = false) =>
  new Date(ts).toLocaleTimeString("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", ...(seconds && { second: "2-digit" }) });
export const day = (ts: string) => new Date(ts).toLocaleDateString("en-GB", { timeZone: zone, day: "numeric", month: "short", year: "numeric" });
export const isoDay = (ts: string) => new Date(ts).toLocaleDateString("en-CA", { timeZone: zone });
export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];

export const nameOf = (d: Detection) => capital([d.color, d.make_model ?? d.label].filter(Boolean).join(" "));

/** The patch of ground in view, for drawing on the map. Mirrors kernels/geometry.py. */
export function footprint(t: Telemetry, hfov: number, aspect: number): [number, number][] | null {
  const h = (t.heading_deg * Math.PI) / 180, p = (t.pitch_deg * Math.PI) / 180, half = Math.tan((hfov * Math.PI) / 360);
  const forward = [Math.sin(h) * Math.cos(p), Math.cos(h) * Math.cos(p), Math.sin(p)];
  const right = [Math.cos(h), -Math.sin(h), 0];
  const up = [right[1] * forward[2] - right[2] * forward[1], right[2] * forward[0] - right[0] * forward[2], right[0] * forward[1] - right[1] * forward[0]];
  const corners: [number, number][] = [];
  for (const [a, b] of [[-1, 1], [1, 1], [1, -1], [-1, -1]]) {
    const ray = forward.map((v, i) => v + a * half * right[i] + ((b * half) / aspect) * up[i]);
    if (ray[2] > -0.05) return null; // looking above the horizon
    corners.push([t.x + (ray[0] * t.alt_m) / -ray[2], t.y + (ray[1] * t.alt_m) / -ray[2]]);
  }
  return corners;
}
