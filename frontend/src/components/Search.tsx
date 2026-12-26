import { useEffect, useState } from "react";
import { api, type Frame, type Site } from "../lib/api";
import { NO_FILTERS, useFocus, type Filters } from "../lib/focus";
import { capital, clock } from "../lib/format";

const OBJECTS = ["person", "vehicle", "truck", "van", "car", "backpack", "smoke"];
const COLORS = ["blue", "white", "red", "silver", "black", "grey"];

export function Search({ mission, site, day, filters, setFilters }: { mission: string; site: Site; day: string; filters: Filters; setFilters: (f: Filters) => void }) {
  const { goTo } = useFocus();
  const [frames, setFrames] = useState<Frame[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (key: keyof Filters) => (e: { target: { value: string } }) => setFilters({ ...filters, [key]: e.target.value });
  const any = Object.values(filters).some(Boolean);

  useEffect(() => {
    let stale = false; // ignore answers to an older query
    const timer = setTimeout(() => {
      const query: Record<string, string> = { limit: filters.q ? "24" : "120" };
      for (const k of ["q", "object", "color", "zone"] as const) if (filters[k].trim()) query[k] = filters[k].trim();
      if (filters.from) query.start = `${day}T${filters.from}:00`;
      if (filters.to) query.end = `${day}T${filters.to}:59`;
      api.frames(mission, query).then((f) => { if (!stale) { setFrames(f); setError(null); } }, (e: Error) => { if (!stale) setError(e.message); });
    }, 200);
    return () => { stale = true; clearTimeout(timer); };
  }, [filters, mission, day]);

  const choose = (key: "object" | "color" | "zone", label: string, options: [string, string][]) => (
    <label>{label}<select value={filters[key]} onChange={set(key)}><option value="">Any</option>{options.map(([v, t]) => <option key={v} value={v}>{capital(t)}</option>)}</select></label>
  );
  return (
    <main className="page">
      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <label className="wide">Describe what you are looking for<input type="search" value={filters.q} onChange={set("q")} placeholder="For example, someone climbing over the fence" maxLength={300} /></label>
        {choose("object", "Object", OBJECTS.map((o) => [o, o]))}
        {choose("color", "Colour", COLORS.map((o) => [o, o]))}
        {choose("zone", "Place", site.zones.map((z) => [z.id, z.name]))}
        <label>From<input type="time" value={filters.from} onChange={set("from")} /></label>
        <label>To<input type="time" value={filters.to} onChange={set("to")} /></label>
        {any && <button type="button" className="secondary" onClick={() => setFilters(NO_FILTERS)}>Clear</button>}
      </form>
      {error ? <p className="caution" role="alert">{error}</p> : frames && <p className="muted" aria-live="polite">{frames.length ? `${frames.length}${!filters.q && frames.length === 120 ? " or more" : ""} ${frames.length === 1 ? "frame" : "frames"}${filters.q ? ", best match first" : ""}` : "No frames match. Remove a filter or widen the times."}</p>}
      <ul className="results">{frames?.map((f) => (
        <li key={f.index}><button onClick={() => goTo(f.index)}>
          {f.has_image ? <img src={api.image(mission, f.index)} alt="" loading="lazy" /> : <div className="blank" />}
          <b>{clock(f.ts, true)}</b><span>{capital(f.caption)}</span>
        </button></li>))}</ul>
    </main>
  );
}
