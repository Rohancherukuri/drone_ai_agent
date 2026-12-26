import { useMemo, useState } from "react";
import { api, type Alert, type Entity, type LogEvent, type Mission, type Severity, type Site } from "../lib/api";
import { useFocus, type Tab } from "../lib/focus";
import { capital, clock, SEVERITIES } from "../lib/format";
import type { Run } from "../lib/tracks";
import { Ask } from "./Ask";
import { Close, SeverityMark } from "./Icons";

const TABS: Tab[] = ["Briefing", "Alerts", "Log", "Objects", "Ask"];
const VERDICT = { confirmed: "Looks genuine", needs_check: "Needs a check", likely_benign: "Probably harmless" };

export function Inspector({ tab, setTab, mission, site, alerts, events, entities, runs, current }: {
  tab: Tab; setTab: (t: Tab) => void; mission: Mission; site: Site; alerts: Alert[]; events: LogEvent[]; entities: Entity[]; runs: Run[]; current: number | null;
}) {
  const { zone, setZone } = useFocus();
  const place = site.zones.find((z) => z.id === zone)?.name;
  const open = alerts.filter((a) => a.status === "open").length;
  const here = <T extends { zone: string | null }>(list: T[]) => (zone ? list.filter((x) => x.zone === zone) : list);
  const running = mission.status === "running" || mission.status === "queued";
  return (
    <aside className="inspector">
      <div className="tabs" role="tablist" aria-label="Details" onKeyDown={(e) => {
        const by = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!by) return;
        e.stopPropagation();
        const next = TABS[(TABS.indexOf(tab) + by + TABS.length) % TABS.length];
        setTab(next); document.getElementById(`tab-${next}`)?.focus();
      }}>{TABS.map((t) => <button key={t} id={`tab-${t}`} role="tab" aria-selected={tab === t} tabIndex={tab === t ? 0 : -1} onClick={() => setTab(t)}>{t}{t === "Alerts" && open > 0 && <span className="badge">{open}</span>}</button>)}</div>
      {place && tab !== "Briefing" && tab !== "Ask" && <p className="filter-note">Only {place}<button className="tool" onClick={() => setZone(null)} title="Show everywhere"><Close /><span className="sr">Show everywhere</span></button></p>}
      <div className="panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "Briefing" && <Briefing mission={mission} alerts={alerts} current={current} />}
        {tab === "Alerts" && <Alerts alerts={here(alerts)} mission={mission.id} current={current} running={running} />}
        {tab === "Log" && <Log events={here(events)} current={current} />}
        {tab === "Objects" && <Objects entities={zone ? entities.filter((e) => e.zones.includes(zone)) : entities} events={events} runs={runs} />}
        {/* Kept mounted, so a conversation survives a look at another tab. */}
        <div className="fill" hidden={tab !== "Ask"}><Ask key={mission.id} mission={mission.id} /></div>
      </div>
    </aside>
  );
}

function Briefing({ mission, alerts, current }: { mission: Mission; alerts: Alert[]; current: number | null }) {
  const { goTo, setSeverity, openTab } = useFocus();
  if (mission.status === "failed") return <p className="pad caution" role="alert">Analysis stopped: {mission.error}</p>;
  const done = mission.status === "done";
  const share = mission.frames_total ? (current ?? 0) / mission.frames_total : 0;
  return (
    <div className="briefing">
      {done ? <p className="lede">{mission.summary}</p> : <div><p className="lede">{mission.status === "queued" ? "Waiting for an analyst to pick this up." : "Analysis is running."}</p>{mission.status === "running" && <progress value={share} aria-label="Progress" />}</div>}
      <ul className="tally">{SEVERITIES.map((s) => { const n = alerts.filter((a) => a.severity === s).length; return (
        <li key={s}><button disabled={!n} onClick={() => { setSeverity(s); openTab("Alerts"); }}><SeverityMark severity={s} /><b>{n}</b> {s}</button></li>); })}</ul>
      {mission.segments.length > 0 && <section><h2>Flight by flight</h2><ol className="rows">{mission.segments.map((s) => (
        <li key={s.first_frame}><button className={current !== null && current >= s.first_frame && current <= s.last_frame ? "current" : ""} onClick={() => goTo(s.first_frame)}><time>{clock(s.from)}</time><span>{s.text}</span></button></li>))}</ol></section>}
      {mission.notes.map((n) => <p key={n} className="muted">{n}</p>)}
      {done && <p className="muted">{mission.summary_by === "template" ? "Summary written from the log, without a language model." : `Summary by ${mission.summary_by}, checked against the log.`}</p>}
    </div>
  );
}

function Alerts({ alerts, mission, current, running }: { alerts: Alert[]; mission: string; current: number | null; running: boolean }) {
  const { goTo, severity, setSeverity } = useFocus();
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const shown = [...alerts].reverse().filter((a) => !severity || a.severity === severity);
  const acknowledge = (a: Alert) => api.acknowledge(mission, a.id).then(() => setError(null), (e: Error) => setError(e.message));
  return <>
    <div className="chips" role="group" aria-label="Severity">{SEVERITIES.map((s: Severity) => <button key={s} aria-pressed={severity === s} onClick={() => setSeverity(severity === s ? null : s)}><SeverityMark severity={s} size={10} />{capital(s)}</button>)}</div>
    {error && <p className="pad caution" role="alert">{error}</p>}
    {!shown.length && <p className="pad muted">{alerts.length ? "No alerts of this severity." : running ? "No alerts so far." : "No alerts were raised."}</p>}
    <ul className="alerts">{shown.map((a) => (
      <li key={a.id} className={`${a.status} ${a.frame === current ? "current" : ""}`}>
        <button className="alert-head" aria-expanded={open === a.id} onClick={() => { setOpen(open === a.id ? null : a.id); goTo(a.frame, a.entity_id); }}>
          <SeverityMark severity={a.severity} size={13} /><span>{a.text}</span>{a.status === "acknowledged" && <small>Seen</small>}
        </button>
        {open === a.id && <div className="alert-body">
          <div className="strip">{pickThree(a.evidence).map((i) => <button key={i} onClick={() => goTo(i, a.entity_id)} title={`Go to frame ${i}`}><img src={api.image(mission, i)} alt={`Frame ${i}`} loading="lazy" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} /></button>)}</div>
          <p><b>What to do</b>{a.review?.action ?? a.recommendation}</p>
          <p><b>Why it fired</b>{capital(a.why)}.</p>
          {a.review && a.review.author !== "playbook" && <p><b>{VERDICT[a.review.verdict]}</b>{a.review.assessment} {a.review.concerns}</p>}
          {a.status === "open" && <button className="primary" onClick={() => acknowledge(a)}>Acknowledge</button>}
        </div>}
      </li>))}</ul>
  </>;
}

/** First, middle and last frame of the evidence. */
const pickThree = (list: number[]) => [...new Set([list[0], list[Math.floor(list.length / 2)], list[list.length - 1]])].filter((i) => i !== undefined);

function Log({ events, current }: { events: LogEvent[]; current: number | null }) {
  const { goTo } = useFocus();
  const [text, setText] = useState("");
  const shown = events.filter((e) => e.text.toLowerCase().includes(text.toLowerCase())).reverse();
  return <>
    <div className="panel-search"><input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter the log" aria-label="Filter the log" /></div>
    {!shown.length && <p className="pad muted">{events.length ? "No entries contain that." : "Nothing logged yet."}</p>}
    <ol className="rows">{shown.map((e) => <li key={e.id}><button className={e.frame === current ? "current" : ""} onClick={() => goTo(e.frame, e.entity_id)}><time>{clock(e.ts)}</time><span>{e.text}</span></button></li>)}</ol>
  </>;
}

function Objects({ entities, events, runs }: { entities: Entity[]; events: LogEvent[]; runs: Run[] }) {
  const { entity, setEntity, goTo } = useFocus();
  const groups = useMemo(() => (["vehicle", "person", "item", "hazard", "animal"] as const).map((c) => [c, entities.filter((e) => e.category === c)] as const).filter(([, l]) => l.length), [entities]);
  const TITLE = { vehicle: "Vehicles", person: "People", item: "Items", hazard: "Hazards", animal: "Animals" };
  if (!entities.length) return <p className="pad muted">Nothing has been identified.</p>;
  return <>{groups.map(([category, list]) => (
    <section key={category} className="objects"><h2>{TITLE[category]}</h2><ul>{list.map((e) => {
      const open = entity === e.id, first = runs.find((r) => r.entity === e.id)?.first ?? e.frames[0];
      return (
        <li key={e.id} className={open ? "open" : ""}>
          <button aria-expanded={open} onClick={() => (open ? setEntity(null) : goTo(first, e.id))}><i className={`swatch ${category}`} /><span>{e.name}</span>
            <small>{e.entries > 0 ? `${e.entries} ${e.entries === 1 ? "entry" : "entries"}` : e.sightings > 1 ? `${e.sightings} visits` : clock(e.first_seen)}</small></button>
          {open && <ol className="rows">{events.filter((x) => x.entity_id === e.id).map((x) => <li key={x.id}><button onClick={() => goTo(x.frame, e.id)}><time>{clock(x.ts)}</time><span>{capital(x.text.replace(e.name, "").trim())}</span></button></li>)}</ol>}
        </li>);
    })}</ul></section>))}</>;
}
