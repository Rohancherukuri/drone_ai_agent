import type { Mission } from "../lib/api";
import type { Player } from "../lib/usePlayer";
import { Back, Forward, Pause, Play } from "./Icons";

export type Layout = "video" | "both" | "map";
const LAYOUTS: [Layout, string][] = [["video", "Video"], ["both", "Both"], ["map", "Map"]];

export function Transport({ player, mission, layout, setLayout, onAlert, hasAlerts, onHelp }: {
  player: Player; mission: Mission | null; layout: Layout; setLayout: (l: Layout) => void; onAlert: (by: 1 | -1) => void; hasAlerts: boolean; onHelp: () => void;
}) {
  const ready = player.frame !== null;
  const running = mission?.status === "running";
  return (
    <div className="transport" role="toolbar" aria-label="Playback">
      <button className="tool" disabled={!ready} onClick={() => player.step(-1)} title="Previous frame (left arrow)"><Back /><span className="sr">Previous frame</span></button>
      <button className="play" disabled={!ready} onClick={player.toggle} title="Play or pause (space)">{player.playing ? <Pause /> : <Play />}<span className="sr">{player.playing ? "Pause" : "Play"}</span></button>
      <button className="tool" disabled={!ready} onClick={() => player.step(1)} title="Next frame (right arrow)"><Forward /><span className="sr">Next frame</span></button>
      <label className="speed"><span className="sr">Speed</span><select value={player.speed} onChange={(e) => player.setSpeed(Number(e.target.value))}>{[0.5, 1, 2, 4].map((s) => <option key={s} value={s}>{s}×</option>)}</select></label>
      <span className="gap" />
      <button className="text" disabled={!hasAlerts} onClick={() => onAlert(-1)} title="Previous alert (P)">Previous alert</button>
      <button className="text" disabled={!hasAlerts} onClick={() => onAlert(1)} title="Next alert (N)">Next alert</button>
      {running && (player.live ? <span className="live">Live</span> : <button className="text" onClick={player.goLive}>Back to live</button>)}
      <span className="gap wide" />
      <div className="segments" role="group" aria-label="View">{LAYOUTS.map(([l, name]) => <button key={l} aria-pressed={layout === l} onClick={() => setLayout(l)}>{name}</button>)}</div>
      <button className="text" onClick={onHelp} title="Keyboard shortcuts (?)">Shortcuts</button>
    </div>
  );
}
