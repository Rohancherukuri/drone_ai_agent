import { useEffect, useRef, useState } from "react";
import { api, type Mission, type Scenario, type Site } from "../lib/api";
import { Close } from "./Icons";

/** Choose a simulated day or upload a video. Cannot be closed until there is something to show. */
export function FootageDialog({ scenarios, site, onStart, onClose }: { scenarios: Scenario[]; site: Site; onStart: (m: Mission) => void; onClose?: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [video, setVideo] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const run = (job: Promise<Mission>) => { setBusy(true); setError(null); job.then(onStart, (e: Error) => { setError(e.message); setBusy(false); }); };
  const upload = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    form.set("video", video!);
    if (!form.get("start")) form.delete("start");
    if (!(form.get("telemetry") as File)?.size) form.delete("telemetry");
    run(api.upload(form));
  };
  return (
    <dialog ref={dialog} className="footage" aria-labelledby="footage-title" onCancel={(e) => { if (onClose) onClose(); else e.preventDefault(); }}>
      <header><h2 id="footage-title">Choose footage</h2>{onClose && <button className="tool" onClick={onClose} title="Close"><Close /><span className="sr">Close</span></button>}</header>
      {error && <p className="caution" role="alert">{error}</p>}
      {scenarios.map((s) => (
        <section key={s.id}>
          <div><h3>{s.name}</h3><p>{s.description}</p><small className="muted">Simulated, {s.frames} frames</small></div>
          <div className="actions"><button className="primary" disabled={busy} onClick={() => run(api.start(s.id, 0.25))}>Watch it live</button><button className="secondary" disabled={busy} onClick={() => run(api.start(s.id, 0))}>Skip to the result</button></div>
        </section>
      ))}
      {site.uploads_open && <form onSubmit={upload}>
        <h3>Your own video</h3>
        <label className={`drop ${over ? "over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); setVideo(e.dataTransfer.files[0] ?? null); }}>
          <input type="file" className="sr" accept="video/*" onChange={(e) => setVideo(e.target.files?.[0] ?? null)} />
          {video ? <b>{video.name}</b> : <span>Drop a video here, or <u>choose a file</u></span>}
        </label>
        <div className="pair"><label>Telemetry CSV, optional<input type="file" name="telemetry" accept=".csv,text/csv" /></label><label>Recorded at, optional<input type="datetime-local" name="start" /></label></div>
        <button className="primary" disabled={busy || !video}>{busy ? "Starting…" : "Analyse video"}</button>
      </form>}
    </dialog>
  );
}
