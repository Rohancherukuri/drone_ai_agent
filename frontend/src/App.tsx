import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Dashboards } from "./components/Dashboards";
import { FootageDialog } from "./components/FootageDialog";
import { SeverityMark } from "./components/Icons";
import { Logs } from "./components/Logs";
import { Inspector } from "./components/Inspector";
import { Search } from "./components/Search";
import { SiteMap } from "./components/SiteMap";
import { Timeline } from "./components/Timeline";
import { Transport, type Layout } from "./components/Transport";
import { Viewer } from "./components/Viewer";
import { api, type Alert, type Mission, type Ready, type Scenario, type Severity, type Site } from "./lib/api";
import { FocusContext, NO_FILTERS, type Filters, type Focus, type Tab } from "./lib/focus";
import { isoDay, setTimezone } from "./lib/format";
import { flightsOf, pathsOf, runsOf } from "./lib/tracks";
import { useMission } from "./lib/useMission";
import { usePlayer } from "./lib/usePlayer";

type Page = "watch" | "search" | "dashboards" | "logs";
const PAGES: [Page, string][] = [["watch", "Watch"], ["search", "Search"], ["dashboards", "Dashboards"], ["logs", "Logs"]];
const KEYS = [["Space", "Play or pause"], ["← →", "One frame back or forward"], ["Shift ← →", "Ten frames"], ["N, P", "Next or previous alert"], ["Esc", "Clear the selection"], ["Scroll", "Zoom the timeline under the pointer"]];

export function App() {
  const [site, setSite] = useState<Site | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [missions, setMissions] = useState<Mission[]>([]);
  const [ready, setReady] = useState<Ready | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [id, setId] = useState<string | null>(() => location.hash.slice(1) || null);
  const [page, setPage] = useState<Page>("watch");
  const [tab, setTab] = useState<Tab>("Briefing");
  const [layout, setLayout] = useState<Layout>("both");
  const [choosing, setChoosing] = useState(false);
  const [entity, setEntity] = useState<string | null>(null);
  const [zone, setZone] = useState<string | null>(null);
  const [severity, setSeverity] = useState<Severity | null>(null);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [notice, setNotice] = useState<Alert | null>(null);
  const help = useRef<HTMLDialogElement>(null);

  const { mission, frames, events, alerts, entities, connected, error } = useMission(id);
  const player = usePlayer(frames, mission);
  const current = player.frame?.index ?? null;
  const flights = useMemo(() => flightsOf(frames), [frames]);
  const runs = useMemo(() => runsOf(frames, flights), [frames, flights]);
  const paths = useMemo(() => pathsOf(frames), [frames]);

  const load = useCallback(() => {
    setFailed(null);
    Promise.all([api.site(), api.scenarios(), api.missions(), api.ready()]).then(([s, sc, m, r]) => {
      setTimezone(s.timezone); setSite(s); setScenarios(sc); setMissions(m); setReady(r);
      setId((now) => (now && m.some((x) => x.id === now) ? now : (m[0]?.id ?? null)));
    }, (e: Error) => setFailed(e.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => { if (id) history.replaceState(null, "", `#${id}`); }, [id]);

  const { seek, toggle, step } = player;
  const goTo = useCallback((index: number, who?: string | null) => { seek(index); if (who !== undefined) setEntity(who); setPage("watch"); }, [seek]);
  const focus = useMemo<Focus>(() => ({
    entity, setEntity, zone, setZone, severity, setSeverity, goTo,
    openTab: (t) => { setTab(t); setPage("watch"); },
    search: (f) => { setFilters({ ...NO_FILTERS, ...f }); setPage("search"); },
  }), [entity, zone, severity, goTo]);

  const jumpAlert = useCallback((by: 1 | -1) => {
    const now = current ?? 0;
    const next = by > 0 ? alerts.find((a) => a.frame > now) ?? alerts[0] : [...alerts].reverse().find((a) => a.frame < now) ?? alerts[alerts.length - 1];
    if (next) goTo(next.frame, next.entity_id);
  }, [alerts, current, goTo]);

  // Announce alerts that arrive while someone is watching, but not the ones already there on load.
  const known = useRef<{ id: string | null; count: number }>({ id: null, count: 0 });
  useEffect(() => {
    const before = known.current;
    if (before.id === id && alerts.length > before.count && mission?.status === "running") setNotice(alerts[alerts.length - 1]);
    if (mission?.status === "done") setNotice(null);
    known.current = { id, count: alerts.length };
  }, [alerts, id, mission?.status]);
  useEffect(() => { if (notice) { const t = setTimeout(() => setNotice(null), 7000); return () => clearTimeout(t); } }, [notice]);

  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.closest("input, select, textarea, dialog[open]") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "?") help.current?.showModal();
      if (page !== "watch") return;
      if (e.key === " " && !el.closest("button, [role=button]")) { e.preventDefault(); toggle(); }
      else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); step((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1)); }
      else if (e.key === "n") jumpAlert(1);
      else if (e.key === "p") jumpAlert(-1);
      else if (e.key === "Escape") { setEntity(null); setZone(null); setSeverity(null); }
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, [page, toggle, step, jumpAlert]);

  if (!site) return <main className="splash">{failed ? <><p className="caution" role="alert">{failed}</p><button className="primary" onClick={load}>Try again</button></> : <p>Loading…</p>}</main>;

  const open = (next: string) => { setId(next); setEntity(null); setZone(null); setSeverity(null); setFilters(NO_FILTERS); setNotice(null); setChoosing(false); setPage("watch"); };
  const start = (m: Mission) => { setMissions((l) => [m, ...l]); setTab("Briefing"); open(m.id); };
  const waiting = !mission ? "Loading…" : mission.status === "failed" ? "There is nothing to show." : "The first frame will appear here.";

  return (
    <FocusContext value={focus}>
      <div className={`app ${page}`}>
        <header className="top">
          <h1>{site.name}</h1>
          <nav aria-label="Pages">{PAGES.map(([p, label]) => <button key={p} aria-current={page === p ? "page" : undefined} disabled={!id && p !== "logs"} onClick={() => setPage(p)}>{label}</button>)}</nav>
          <div className="top-end">
            {!connected && id && <span className="caution">Connection lost, trying again</span>}
            {mission?.status === "running" && <span className="muted">Frame {frames.length ? frames[frames.length - 1].index : 0}{mission.frames_total ? ` of ${mission.frames_total}` : ""}</span>}
            {missions.length > 0 && <select aria-label="Footage" value={id ?? ""} onChange={(e) => open(e.target.value)}>{missions.map((m) => <option key={m.id} value={m.id}>{m.name} ({new Date(m.created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })})</option>)}</select>}
            {id && <button className="primary" onClick={() => setChoosing(true)}>New footage</button>}
          </div>
        </header>

        {id && error && <p className="banner caution" role="alert">{error}</p>}
        {id && <main className="watch-page" hidden={page !== "watch"}>
          <div className="stage">
            <div className={`views ${layout}`}>
              {layout !== "map" && <Viewer frame={player.frame} waiting={waiting} />}
              {layout !== "video" && <SiteMap site={site} frame={player.frame} paths={paths} alerts={alerts} />}
              <div className="notice-space" aria-live="assertive">{notice && page === "watch" && <button className="notice" onClick={() => { goTo(notice.frame, notice.entity_id); setTab("Alerts"); setNotice(null); }}><SeverityMark severity={notice.severity} size={14} />{notice.text}</button>}</div>
            </div>
            <Transport player={player} mission={mission} layout={layout} setLayout={setLayout} onAlert={jumpAlert} hasAlerts={alerts.length > 0} onHelp={() => help.current?.showModal()} />
            <Timeline frames={frames} flights={flights} runs={runs} alerts={alerts} entities={entities} total={mission?.frames_total ?? 0} current={current} onSeek={seek} />
          </div>
          {mission && <Inspector tab={tab} setTab={setTab} mission={mission} site={site} alerts={alerts} events={events} entities={entities} runs={runs} current={current} />}
        </main>}
        {id && page === "search" && <Search mission={id} site={site} day={frames[0] ? isoDay(frames[0].ts) : ""} filters={filters} setFilters={setFilters} />}
        {id && page === "dashboards" && <Dashboards key={id} mission={id} model={Boolean(ready?.language_model)} />}

        {page === "logs" && <Logs mission={id} />}

        {(choosing || (!id && page !== "logs")) && <FootageDialog scenarios={scenarios} site={site} onStart={start} onClose={id ? () => setChoosing(false) : undefined} />}
        <dialog ref={help} className="help" aria-labelledby="help-title"><h2 id="help-title">Keyboard shortcuts</h2><dl>{KEYS.map(([k, what]) => <div key={k}><dt>{k}</dt><dd>{what}</dd></div>)}</dl><form method="dialog"><button className="primary">Close</button></form></dialog>
      </div>
    </FocusContext>
  );
}
