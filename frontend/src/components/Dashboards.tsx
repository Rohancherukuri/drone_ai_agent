import { Renderer } from "@openuidev/react-lang";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { library, TOOLS } from "../openui/library";

const PRESETS = ["Overview", "Vehicles", "People", "Zones", "Drone"];

export function Dashboards({ mission, model }: { mission: string; model: boolean }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<{ program: string; by: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState("Overview");
  const tools = useMemo(() => Object.fromEntries(TOOLS.map((t) => [t.name, (args: Record<string, unknown>) => api.data(mission, t.name, args)])), [mission]);

  const make = useCallback(async (prompt: string) => {
    setBusy(true); setError(null); setAsked(prompt);
    try { setResult(await api.dashboard(mission, prompt)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }, [mission]);
  useEffect(() => { make("Overview"); }, [make]);

  return (
    <main className="page">
      <form className="filters" onSubmit={(e) => { e.preventDefault(); if (text.trim()) make(text.trim()); }}>
        <div className="segments" role="group" aria-label="Ready-made dashboards">{PRESETS.map((p) => <button type="button" key={p} aria-pressed={asked === p} onClick={() => make(p)}>{p === "Zones" ? "Places" : p}</button>)}</div>
        <label className="wide">Or describe the dashboard you want<input value={text} onChange={(e) => setText(e.target.value)} placeholder="For example, alerts at the gate and a table of vehicles" maxLength={500} /></label>
        <button className="primary" disabled={busy || !text.trim()}>{busy ? "Building…" : "Build"}</button>
      </form>
      {error && <p className="caution" role="alert">{error}</p>}
      {result?.by.startsWith("preset") && !PRESETS.includes(asked) && (
        <p className="muted">{model ? "The model's layout could not be used, so this is the closest ready-made one." : "No language model is connected, so this is the closest ready-made dashboard."}</p>)}
      {result && <Renderer key={result.program} response={result.program} library={library} toolProvider={tools} onError={(e) => e.length && console.warn("Dashboard:", e)} />}
    </main>
  );
}
