import { useEffect, useState } from "react";
import { api, type Frame, type Site } from "../lib/api";
import { clock } from "../lib/format";

const OBJECTS = ["person", "vehicle", "truck", "van", "car", "backpack", "smoke"];
const COLORS = ["blue", "white", "red", "silver", "black", "grey"];

export function Find({ mission, site, day, onPick }: { mission: string; site: Site; day: string; onPick: (i: number) => void }) {
  const [form, setForm] = useState({ q: "", object: "", color: "", zone: "", from: "", to: "" });
  const [frames, setFrames] = useState<Frame[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

  useEffect(() => {
    let stale = false;
    const timer = setTimeout(() => {
      const query: Record<string, string> = { limit: form.q ? "24" : "120" };
      for (const k of ["q", "object", "color", "zone"] as const) if (form[k].trim()) query[k] = form[k].trim();
      if (form.from) query.start = `${day}T${form.from}:00`;
      if (form.to) query.end = `${day}T${form.to}:59`;
      api.frames(mission, query).then((f) => { if (!stale) { setFrames(f); setError(null); } }, (e) => !stale && setError(e.message));
    }, 250);
    return () => { stale = true; clearTimeout(timer); };
  }, [form, mission, day]);

  const pick = (key: "object" | "color" | "zone", label: string, options: [string, string][]) => (
    <label>{label}<select value={form[key]} onChange={set(key)}><option value="">Any</option>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
  );
  return (
    <section className="find">
      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <label className="wide">Describe it<input type="search" value={form.q} onChange={set("q")} placeholder="someone climbing over the fence" maxLength={300} /></label>
        {pick("object", "Object", OBJECTS.map((o) => [o, o]))}
        {pick("color", "Colour", COLORS.map((o) => [o, o]))}
        {pick("zone", "Place", site.zones.map((z) => [z.id, z.name]))}
        <label>From<input type="time" value={form.from} onChange={set("from")} /></label>
        <label>To<input type="time" value={form.to} onChange={set("to")} /></label>
      </form>
      {error ? <p className="warn" role="alert">{error}</p> : frames && <p className="quiet">{frames.length ? `${frames.length}${!form.q && frames.length === 120 ? " or more" : ""} frames${form.q ? ", best match first" : ""}` : "No frames match. Remove a filter or widen the times."}</p>}
      <ul className="frames">
        {frames?.map((f) => (
          <li key={f.index}><button onClick={() => onPick(f.index)}>
            {f.has_image ? <img src={api.image(mission, f.index)} alt="" loading="lazy" /> : <div className="no-image" />}
            <strong>{clock(f.ts, true)}</strong><span>{f.caption}</span>
          </button></li>
        ))}
      </ul>
    </section>
  );
}
