import { useState } from "react";
import { api, type Mission, type Scenario, type Site } from "../lib/api";

export function Start({ scenarios, site, onStart, onClose }: { scenarios: Scenario[]; site: Site; onStart: (m: Mission) => void; onClose?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = (job: Promise<Mission>) => { setBusy(true); setError(null); job.then(onStart, (e) => { setError(e.message); setBusy(false); }); };

  return (
    <section className="start">
      <div className="start-head"><h2>Choose footage</h2>{onClose && <button className="link" onClick={onClose}>Close</button>}</div>
      {error && <p className="warn" role="alert">{error}</p>}
      <div className="start-grid">
        {scenarios.map((s) => (
          <article key={s.id}><h3>{s.name}</h3><p>{s.description}</p><p className="quiet">Simulated, {s.frames} frames</p>
            <div className="row"><button disabled={busy} onClick={() => run(api.start(s.id, 0.25))}>Watch it live</button><button className="link" disabled={busy} onClick={() => run(api.start(s.id, 0))}>Skip to the result</button></div></article>
        ))}
        {site.uploads_open && (
          <article><h3>Your own video</h3>
            <form onSubmit={(e) => { e.preventDefault(); const form = new FormData(e.currentTarget); if (!form.get("start")) form.delete("start"); if (!(form.get("telemetry") as File)?.size) form.delete("telemetry"); run(api.upload(form)); }}>
              <label>Video<input type="file" name="video" accept="video/*" required /></label>
              <label>Telemetry CSV, if you have it<input type="file" name="telemetry" accept=".csv,text/csv" /></label>
              <label>Recorded at<input type="datetime-local" name="start" /></label>
              <button disabled={busy}>{busy ? "Starting…" : "Analyse video"}</button>
            </form></article>
        )}
      </div>
    </section>
  );
}
