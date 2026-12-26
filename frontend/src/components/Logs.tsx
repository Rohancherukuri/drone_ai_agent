import { Fragment, useEffect, useRef, useState } from "react";
import { api, NeedsKey, type LogEntry, type LogLevel } from "../lib/api";

const LEVELS: [LogLevel, string][] = [["debug", "Everything"], ["info", "Info and above"], ["warning", "Warnings and errors"], ["error", "Errors only"]];
const HIDDEN = new Set(["logger", "instance", "exception", "stack", "request"]); // shown when a line is opened
const time = (ts: string) => new Date(ts).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const brief = (e: LogEntry) => Object.entries(e.fields).filter(([k]) => !HIDDEN.has(k)).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join("  ");

/** Every service's log as one timeline. New lines arrive by themselves until it is paused. */
export function Logs({ mission }: { mission: string | null }) {
  const [services, setServices] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [level, setLevel] = useState<LogLevel>("info");
  const [text, setText] = useState("");
  const [only, setOnly] = useState(false);
  const [request, setRequest] = useState("");
  const [live, setLive] = useState(true);
  const [entries, setEntries] = useState<LogEntry[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [locked, setLocked] = useState(false);
  const [key, setKey] = useState(""); // kept in memory only
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);

  useEffect(() => {
    let stale = false, timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      const query: [string, string][] = [["level", level], ["limit", "500"], ...chosen.map((s): [string, string] => ["service", s])];
      if (text.trim()) query.push(["q", text.trim()]);
      if (only && mission) query.push(["mission", mission]);
      if (request) query.push(["request", request]);
      try {
        const page = await api.logs(query, key);
        if (stale) return;
        setServices((s) => [...new Set([...s, ...page.services])].sort()); setEntries(page.entries); setError(null); setLocked(false);
      } catch (e) {
        if (stale) return;
        if (e instanceof NeedsKey) { setLocked(true); return; }
        setError((e as Error).message);
      }
      if (live) timer = setTimeout(load, 2000);
    };
    timer = setTimeout(load, 200);
    return () => { stale = true; clearTimeout(timer); };
  }, [chosen, level, text, only, mission, request, live, key]);

  // Stay at the newest line, unless someone has scrolled up to read.
  useEffect(() => { if (atEnd.current) box.current?.scrollTo({ top: box.current.scrollHeight }); }, [entries]);

  if (locked) return (
    <main className="page"><form className="key-form" onSubmit={(e) => { e.preventDefault(); setKey(String(new FormData(e.currentTarget).get("key"))); setLocked(false); }}>
      <h2>Logs need the access key</h2><p className="muted">It is the API_KEY value in the server's settings.{key && " The last one was not accepted."}</p>
      <label>Access key<input name="key" type="password" autoComplete="off" required /></label><button className="primary">Show logs</button></form></main>);

  return (
    <main className="page logs-page">
      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <label className="wide">Contains<input type="search" value={text} onChange={(e) => setText(e.target.value)} maxLength={200} /></label>
        <label>Level<select value={level} onChange={(e) => setLevel(e.target.value as LogLevel)}>{LEVELS.map(([l, name]) => <option key={l} value={l}>{name}</option>)}</select></label>
        {mission && <div className="segments" role="group" aria-label="Scope"><button type="button" aria-pressed={!only} onClick={() => setOnly(false)}>All activity</button><button type="button" aria-pressed={only} onClick={() => setOnly(true)}>This footage</button></div>}
        <button type="button" className="secondary" onClick={() => setLive(!live)}>{live ? "Pause" : "Resume"}</button>
      </form>
      <div className="chips" role="group" aria-label="Services">{services.map((s) => <button key={s} aria-pressed={chosen.includes(s)} onClick={() => setChosen(chosen.includes(s) ? chosen.filter((x) => x !== s) : [...chosen, s])}>{s}</button>)}
        {request && <button aria-pressed="true" onClick={() => setRequest("")} title="Show every request">One request ×</button>}</div>
      {error && <p className="caution" role="alert">{error}</p>}
      <div className="log-box" ref={box} tabIndex={0} aria-label="Log lines" onScroll={(e) => { const b = e.currentTarget; atEnd.current = b.scrollHeight - b.scrollTop - b.clientHeight < 40; }}>
        {entries?.length === 0 && <p className="pad muted">No lines match. Choose a lower level or remove a filter.</p>}
        <table><thead className="sr"><tr><th>Time</th><th>Service</th><th>Message</th></tr></thead><tbody>{entries?.map((e, i) => {
          const id = `${e.ts}-${e.service}-${e.message}-${i > 0 && entries[i - 1].ts === e.ts ? i : 0}`, show = open === id;
          const trace = String(e.fields.exception ?? e.fields.stack ?? "");
          return <Fragment key={id}>
            <tr className={`${e.level} ${show ? "open" : ""}`} onClick={() => setOpen(show ? null : id)}>
              <td><button aria-expanded={show} title={new Date(e.ts).toLocaleString()}>{time(e.ts)}</button></td><td>{e.service}</td>
              <td><b>{e.message}</b> <span>{brief(e)}</span></td></tr>
            {show && <tr className="detail"><td colSpan={3}><dl>{Object.entries({ time: e.ts, level: e.level, ...e.fields }).filter(([k]) => k !== "exception" && k !== "stack").map(([k, v]) => (
              <div key={k}><dt>{k}</dt><dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}{k === "request" && !request && <button className="follow" onClick={() => { setRequest(String(v)); setLevel("debug"); }}>Follow this request</button>}</dd></div>))}</dl>
              {trace && <pre>{trace}</pre>}</td></tr>}
          </Fragment>;
        })}</tbody></table>
      </div>
    </main>
  );
}
