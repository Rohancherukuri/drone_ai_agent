import { useState } from "react";
import { api, type Box, type Frame } from "../lib/api";
import { useFocus } from "../lib/focus";
import { capital, clock, day, nameOf } from "../lib/format";
import { Boxes } from "./Icons";

const READERS: Record<string, string> = { text: "Text reader", mirage: "Mirage", vlm: "Vision model", "mirage+vlm": "Mirage and vision model", motion: "Movement detection" };

/** Enlarges the selected object. People are only a few pixels tall from drone height. */
function Magnifier({ src, box, name }: { src: string; box: Box; name: string }) {
  const zoom = Math.min(9, Math.max(2.5, 0.16 / Math.max(box.x2 - box.x1, 0.01)));
  const pan = (centre: number, size: number) => `${Math.max(0, Math.min(100, ((centre * size - 0.5) / (size - 1)) * 100))}%`;
  const tall = (zoom * 9) / 16;
  return (
    <figure className="magnifier">
      <div style={{ backgroundImage: `url(${src})`, backgroundSize: `${zoom * 100}% ${tall * 100}%`, backgroundPosition: `${pan((box.x1 + box.x2) / 2, zoom)} ${pan((box.y1 + box.y2) / 2, tall)}` }} />
      <figcaption>{name}</figcaption>
    </figure>
  );
}

export function Viewer({ frame, waiting }: { frame: Frame | null; waiting: string }) {
  const { entity, setEntity } = useFocus();
  const [boxes, setBoxes] = useState(true);
  if (!frame) return <div className="viewer"><p className="stage-note">{waiting}</p></div>;
  const src = api.image(frame.mission, frame.index);
  const chosen = entity ? frame.detections.find((d) => d.entity_id === entity) : undefined;
  return (
    <figure className="viewer">
      <div className="picture" onClick={() => setEntity(null)}>
          {frame.has_image ? <img src={src} alt={frame.caption} /> : <p className="stage-note">This frame arrived as text only.</p>}
          {boxes && frame.detections.map((d, i) => d.box && (
            <button key={d.track_id ?? i} className={`box ${d.category} ${entity && d.entity_id !== entity ? "dim" : ""} ${entity && d.entity_id === entity ? "chosen" : ""}`}
              style={{ left: `${d.box.x1 * 100}%`, top: `${d.box.y1 * 100}%`, width: `${(d.box.x2 - d.box.x1) * 100}%`, height: `${(d.box.y2 - d.box.y1) * 100}%` }}
              onClick={(e) => { e.stopPropagation(); setEntity(d.entity_id === entity ? null : d.entity_id); }} aria-pressed={d.entity_id === entity} title="Follow this object">
              <span className={d.box.y1 < 0.08 ? "below" : ""}>{nameOf(d)}</span>
            </button>
          ))}
          <div className="stamp"><b>{clock(frame.ts, true)}</b> {day(frame.ts)}</div>
          {chosen?.box && frame.has_image && <Magnifier src={src} box={chosen.box} name={nameOf(chosen)} />}
      </div>
      <figcaption>
        <p>{capital(frame.caption)}</p>
        <small>Frame {frame.index}, {READERS[frame.provider] ?? frame.provider}</small>
        <button className="tool" aria-pressed={boxes} onClick={() => setBoxes(!boxes)} title="Show or hide outlines"><Boxes /><span className="sr">Outlines</span></button>
        {frame.degraded && <small className="caution">{frame.degraded}</small>}
      </figcaption>
    </figure>
  );
}
