import { useEffect, useRef, useState } from "react";
import { api, type Alert, type Answer, type Entity, type LogEvent, type Site } from "../lib/api";
import { clock, SEVERITY } from "../lib/format";
import { Mark } from "./Mark";

const VERDICT = { confirmed: "Looks genuine", needs_check: "Needs a check", likely_benign: "Probably harmless" };

export function Alerts({ mission, alerts, current, onPick, running }: { mission: string; alerts: Alert[]; current: number | null; onPick: (i: number) => void; running: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!alerts.length) return <p className="quiet pad">{running ? "No alerts so far." : "No alerts were raised."}</p>;
  return (
    <ul className="alerts">
      {error && <li className="warn pad" role="alert">{error}</li>}
      {[...alerts].reverse().map((a) => (
        <li key={a.id} className={`${a.status} ${current === a.frame ? "current" : ""}`}>
          <button className="alert-head" aria-expanded={open === a.id} onClick={() => { setOpen(open === a.id ? null : a.id); onPick(a.frame); }}>
            <Mark severity={a.severity} />
            <span><strong>{a.text}</strong><small>{SEVERITY[a.severity].label}{a.status === "acknowledged" && ", acknowledged"}</small></span>
          </button>
          {open === a.id && (
            <div className="alert-body">
              <p><b>Do this:</b> {a.review?.action ?? a.recommendation}</p>
              <p><b>Why it fired:</b> {a.why}.</p>
              {a.review && a.review.author !== "playbook" && <p><b>{VERDICT[a.review.verdict]}:</b> {a.review.assessment} {a.review.concerns}</p>}
              <div className="row">
                {a.evidence.length > 1 && <button className="link" onClick={() => onPick(a.evidence[0])}>See when it began</button>}
                {a.status === "open" && <button className="small" onClick={() => api.acknowledge(mission, a.id).then(() => setError(null), (e) => setError(e.message))}>Acknowledge</button>}
              </div>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

export function Log({ events, current, onPick }: { events: LogEvent[]; current: number | null; onPick: (i: number) => void }) {
  if (!events.length) return <p className="quiet pad">Nothing logged yet.</p>;
  return (
    <ol className="log">
      {[...events].reverse().map((e) => (
        <li key={e.id}><button className={current === e.frame ? "current" : ""} onClick={() => onPick(e.frame)}><time>{clock(e.ts)}</time><span>{e.text}</span></button></li>
      ))}
    </ol>
  );
}

export function Objects({ entities, site, onPick, running }: { entities: Entity[]; site: Site; onPick: (i: number) => void; running: boolean }) {
  if (!entities.length) return <p className="quiet pad">{running ? "Objects are listed when the footage ends." : "No objects were identified."}</p>;
  const zone = (id: string) => site.zones.find((z) => z.id === id)?.name ?? id;
  return (
    <ul className="log">
      {entities.map((e) => (
        <li key={e.id}><button onClick={() => onPick(e.frames[0])}>
          <time>{clock(e.first_seen)}</time>
          <span>{e.name}<small>{[e.sightings > 1 && `${e.sightings} visits`, e.entries > 0 && `${e.entries} ${e.entries === 1 ? "entry" : "entries"}`, e.zones.map(zone).join(", ")].filter(Boolean).join("; ")}</small></span>
        </button></li>
      ))}
    </ul>
  );
}

const STARTERS = ["What objects were in the video?", "How many times did the blue Ford F150 enter?", "What happened at midnight?", "What should I do first?"];

export function Ask({ mission, onPick }: { mission: string; onPick: (i: number) => void }) {
  const [turns, setTurns] = useState<{ question: string; answer?: Answer; error?: string }[]>([]);
  const [text, setText] = useState("");
  const [session] = useState(() => Math.random().toString(36).slice(2));
  const end = useRef<HTMLDivElement>(null);
  const waiting = turns.length > 0 && !turns[turns.length - 1].answer && !turns[turns.length - 1].error;
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [turns]);

  const ask = async (question: string) => {
    if (!question.trim() || waiting) return;
    setText("");
    setTurns((t) => [...t, { question }]);
    const result = await api.ask(mission, question, session).then((answer) => ({ answer }), (e: Error) => ({ error: e.message }));
    setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, ...result } : x)));
  };

  return (
    <div className="ask">
      <div className="turns" aria-live="polite">
        {!turns.length && <div className="starters"><p>Ask about anything in this footage.</p>{STARTERS.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}</div>}
        {turns.map((t, i) => (
          <div key={i} className="turn">
            <p className="question">{t.question}</p>
            {t.answer ? <>
              <p>{t.answer.text}</p>
              {t.answer.frames.length > 0 && <div className="cites">{t.answer.frames.slice(0, 8).map((f) => (
                <button key={f} onClick={() => onPick(f)} aria-label={`Go to frame ${f}`}><img src={api.image(mission, f)} alt="" loading="lazy" onError={(e) => { e.currentTarget.hidden = true; }} /><span>{f}</span></button>))}</div>}
              <small className="quiet">{t.answer.by === "index" ? "Answered from the index, without a language model" : `Answered by ${t.answer.by}`}</small>
            </> : t.error ? <p className="warn" role="alert">{t.error}</p> : <p className="quiet">Looking through the footage…</p>}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask a question" aria-label="Ask a question" maxLength={500} />
        <button disabled={!text.trim() || waiting}>Ask</button>
      </form>
    </div>
  );
}
