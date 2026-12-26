import { useCallback, useEffect, useMemo, useState } from "react";
import type { Frame, Mission } from "./api";
import { api } from "./api";

export interface Player {
  frame: Frame | null; at: number; playing: boolean; live: boolean; speed: number;
  setSpeed: (speed: number) => void; toggle: () => void; step: (by: number) => void; seek: (index: number) => void; goLive: () => void;
}
const FRAMES_PER_SECOND = 4;

/** Playback over the analysed frames. While analysis runs it follows the newest frame until someone moves. */
export function usePlayer(frames: Frame[], mission: Mission | null): Player {
  const [position, setPosition] = useState<number | null>(null); // null follows the newest frame
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const running = mission?.status === "running" || mission?.status === "queued";
  const last = frames.length - 1;
  const at = position === null ? last : Math.min(position, last);
  const live = running && position === null;

  useEffect(() => { setPosition(null); setPlaying(false); }, [mission?.id]);

  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setPosition((p) => {
      const next = (p ?? last) + 1;
      if (next < last) return next;
      setPlaying(false);
      return running ? null : last;
    }), 1000 / (FRAMES_PER_SECOND * speed));
    return () => clearInterval(timer);
  }, [playing, speed, last, running]);

  // Fetch the next few pictures early, so playback does not flicker.
  useEffect(() => {
    for (const f of frames.slice(at + 1, at + 5)) if (f.has_image) new Image().src = api.image(f.mission, f.index);
  }, [at, frames]);

  const seek = useCallback((index: number) => {
    // Frame numbers normally match positions, but a failed frame can leave a gap.
    const found = frames.findIndex((f) => f.index >= index);
    setPosition(found < 0 ? last : found);
  }, [frames, last]);
  const step = useCallback((by: number) => { setPlaying(false); setPosition(Math.max(0, Math.min(last, at + by))); }, [at, last]);
  const toggle = useCallback(() => {
    if (!playing && at >= last && !running) setPosition(0); // play again from the start
    else if (!playing) setPosition(at);
    setPlaying(!playing);
  }, [playing, at, last, running]);
  const goLive = useCallback(() => { setPlaying(false); setPosition(null); }, []);

  return useMemo(() => ({ frame: frames[at] ?? null, at, playing, live, speed, setSpeed, toggle, step, seek, goLive }),
    [frames, at, playing, live, speed, toggle, step, seek, goLive]);
}
