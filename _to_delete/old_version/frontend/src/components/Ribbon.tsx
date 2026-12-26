import { useMemo } from "react";
import type { Alert, Frame } from "../lib/api";
import { clock, SEVERITY } from "../lib/format";

const GAP_MS = 5 * 60 * 1000;

/** The whole day as one strip. Time in the dock is cut out, so each block is a flight. */
export function Ribbon({ frames, alerts, total, current, onPick }: {
  frames: Frame[]; alerts: Alert[]; total: number; current: number | null; onPick: (index: number) => void;
}) {
  const flights = useMemo(() => {
    const out: { first: Frame; last: Frame }[] = [];
    for (const f of frames) {
      const prev = out[out.length - 1];
      if (prev && Date.parse(f.ts) - Date.parse(prev.last.ts) <= GAP_MS) prev.last = f;
      else out.push({ first: f, last: f });
    }
    return out;
  }, [frames]);
  const span = Math.max(total, frames.length, 1);
  const at = (index: number) => `${((index - 1) / span) * 100}%`;
  const now = frames.find((f) => f.index === current);

  return (
    <div className="ribbon">
      <div className="ribbon-strip">
        {flights.map(({ first, last }) => (
          <div key={first.index} className="flight" style={{ left: at(first.index), width: `calc(${((last.index - first.index + 1) / span) * 100}% - 3px)` }}>
            <span>{clock(first.ts)}</span>
          </div>
        ))}
        {current !== null && <div className="cursor" style={{ left: at(current) }} />}
        <input type="range" min={1} max={span} value={current ?? 1} disabled={!frames.length} aria-label="Move through the footage"
          aria-valuetext={now ? `Frame ${now.index}, ${clock(now.ts, true)}` : undefined}
          onChange={(e) => onPick(Math.min(Number(e.target.value), frames.length ? frames[frames.length - 1].index : 1))} />
        {alerts.map((a) => (
          <button key={a.id} className={`pin ${a.severity}`} style={{ left: at(a.frame) }} onClick={() => onPick(a.frame)}
            title={`${SEVERITY[a.severity].label}: ${a.text}`} aria-label={`${SEVERITY[a.severity].label} alert: ${a.text}`}>
            <svg viewBox="0 0 14 14" width="13" height="13"><path d={SEVERITY[a.severity].mark} /></svg>
          </button>
        ))}
      </div>
    </div>
  );
}
