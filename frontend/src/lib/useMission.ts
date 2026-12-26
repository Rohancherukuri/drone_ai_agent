import { useEffect, useRef, useState } from "react";
import { api, type Alert, type Entity, type Frame, type LogEvent, type Mission } from "./api";

export interface MissionData { mission: Mission | null; frames: Frame[]; events: LogEvent[]; alerts: Alert[]; entities: Entity[]; connected: boolean; error: string | null }
const EMPTY: MissionData = { mission: null, frames: [], events: [], alerts: [], entities: [], connected: true, error: null };

/** Add or replace by key, keeping order. Live messages can repeat what the first load already had. */
function upsert<T>(list: T[], item: T, key: (x: T) => string | number, order: (a: T, b: T) => number): T[] {
  const k = key(item);
  const at = list.findIndex((x) => key(x) === k);
  if (at >= 0) return list.map((x, i) => (i === at ? item : x));
  const next = [...list, item];
  return list.length && order(list[list.length - 1], item) > 0 ? next.sort(order) : next;
}

/** Loads a mission and keeps it current over a WebSocket, reconnecting if the line drops. */
export function useMission(id: string | null): MissionData {
  const [data, setData] = useState<MissionData>(EMPTY);
  const retry = useRef(0);

  useEffect(() => {
    setData(EMPTY);
    if (!id) return;
    let stopped = false;
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let refreshing = false;

    /** Objects change with nearly every frame, so they are fetched at most every two seconds. */
    const refreshObjects = () => {
      if (refreshing) return;
      refreshing = true;
      setTimeout(() => {
        refreshing = false;
        if (!stopped) api.entities(id).then((entities) => !stopped && setData((d) => ({ ...d, entities }))).catch(fail);
      }, 2000);
    };

    const load = async () => {
      const [frames, events, alerts, entities] = await Promise.all([api.allFrames(id), api.events(id), api.alerts(id), api.entities(id)]);
      if (stopped) return;
      setData((d) => ({
        ...d, entities, error: null,
        frames: d.frames.reduce((l, x) => upsert(l, x, (f) => f.index, (a, b) => a.index - b.index), frames),
        events: d.events.reduce((l, x) => upsert(l, x, (e) => e.id, (a, b) => a.frame - b.frame), events),
        alerts,
      }));
    };
    const fail = (e: Error) => !stopped && setData((d) => ({ ...d, error: e.message }));

    const connect = () => {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/missions/${id}/live`);
      socket.onopen = () => {
        retry.current = 0;
        setData((d) => ({ ...d, connected: true }));
        load().catch(fail); // after subscribing, so nothing is missed in between
      };
      socket.onmessage = (message) => {
        const { type, data: x } = JSON.parse(message.data);
        setData((d) => {
          if (type === "frame") return { ...d, frames: upsert(d.frames, x as Frame, (f) => f.index, (a, b) => a.index - b.index) };
          if (type === "event") return { ...d, events: upsert(d.events, x as LogEvent, (e) => e.id, (a, b) => a.frame - b.frame) };
          if (type === "alert") return { ...d, alerts: upsert(d.alerts, x as Alert, (a) => a.id, (a, b) => a.frame - b.frame) };
          if (type === "review") return { ...d, alerts: d.alerts.map((a) => (a.id === x.id ? { ...a, review: x.review } : a)) };
          return { ...d, mission: x as Mission };
        });
        if (type === "event") refreshObjects();
        if (type === "mission" && x.status === "done") api.entities(id).then((entities) => !stopped && setData((d) => ({ ...d, entities }))).catch(fail);
      };
      socket.onclose = (e) => {
        if (stopped) return;
        if (e.code === 4404) return fail(new Error("That mission no longer exists. Start a new one."));
        setData((d) => ({ ...d, connected: false }));
        timer = setTimeout(connect, Math.min(1000 * 2 ** retry.current++, 15000));
      };
    };
    connect();
    return () => { stopped = true; clearTimeout(timer); socket?.close(); };
  }, [id]);

  return data;
}
