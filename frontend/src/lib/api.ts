export type Severity = "low" | "medium" | "high" | "critical";
export interface Box { x1: number; y1: number; x2: number; y2: number }
export interface Detection {
  category: string; label: string; color: string | null; make_model: string | null; detail: string | null;
  activity: string | null; confidence: number; box: Box | null; world: [number, number] | null; zone: string | null;
  track_id: string | null; entity_id: string | null;
}
export interface Telemetry { x: number; y: number; alt_m: number; heading_deg: number; pitch_deg: number; battery_pct: number; link_pct: number }
export interface Frame {
  mission: string; index: number; ts: string; caption: string; provider: string; degraded: string | null;
  detections: Detection[]; telemetry: Telemetry | null; has_image: boolean; score: number | null;
}
export interface LogEvent { id: string; ts: string; frame: number; kind: string; category: string; text: string; zone: string | null; entity_id: string | null }
export interface Review { verdict: "confirmed" | "needs_check" | "likely_benign"; assessment: string; action: string; concerns: string; author: string }
export interface Alert {
  id: string; ts: string; frame: number; title: string; severity: Severity; text: string; recommendation: string; why: string;
  zone: string | null; entity_id: string | null; evidence: number[]; status: "open" | "acknowledged"; review: Review | null;
}
export interface Entity { id: string; category: string; name: string; first_seen: string; last_seen: string; sightings: number; entries: number; zones: string[]; frames: number[] }
export interface Segment { from: string; to: string; first_frame: number; last_frame: number; alerts: number; text: string }
export interface Mission {
  id: string; name: string; source: string; status: "queued" | "running" | "done" | "failed"; created_at: string; frames_done: number;
  frames_total: number | null; summary: string | null; summary_by: string | null; segments: Segment[]; error: string | null; notes: string[];
}
export interface Zone { id: string; name: string; kind: string; polygon: [number, number][] }
export interface Site { name: string; timezone: string; size_m: [number, number]; camera: { hfov_deg: number; aspect: number }; zones: Zone[]; uploads_open: boolean }
export interface Scenario { id: string; name: string; description: string; frames: number }
export interface Ready { language_model: string | null; language_model_problem: string | null }
export interface Answer { text: string; frames: number[]; by: string }

export type LogLevel = "debug" | "info" | "warning" | "error" | "critical";
export interface LogEntry { ts: string; level: LogLevel; service: string; message: string; fields: Record<string, unknown> }
export class NeedsKey extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("The server did not respond. Check that it is running.");
  }
  if (response.status === 401) throw new NeedsKey("This needs the access key.");
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `The server returned an error (${response.status}).`);
  }
  return response.json();
}

const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  site: () => call<Site>("/site"),
  ready: () => call<Ready>("/ready"),
  scenarios: () => call<Scenario[]>("/scenarios"),
  missions: () => call<Mission[]>("/missions"),
  start: (scenario: string, delay_s: number) => call<Mission>("/missions", send("POST", { scenario, delay_s })),
  upload: (form: FormData) => call<Mission>("/missions/upload", { method: "POST", body: form }),
  alerts: (id: string) => call<Alert[]>(`/missions/${id}/alerts`),
  events: (id: string) => call<LogEvent[]>(`/missions/${id}/events`),
  entities: (id: string) => call<Entity[]>(`/missions/${id}/entities`),
  acknowledge: (id: string, alert: string) => call<Alert>(`/missions/${id}/alerts/${alert}`, send("PATCH", { status: "acknowledged" })),
  frames: (id: string, query: Record<string, string>) => call<Frame[]>(`/missions/${id}/frames?${new URLSearchParams(query)}`),
  async allFrames(id: string) {
    const all: Frame[] = [];
    for (;;) {
      const page = await api.frames(id, { limit: "500", offset: String(all.length) });
      all.push(...page);
      if (page.length < 500) return all;
    }
  },
  ask: (id: string, question: string, session: string) => call<Answer>(`/missions/${id}/ask`, send("POST", { question, session })),
  dashboard: (id: string, prompt: string) => call<{ program: string; by: string }>(`/missions/${id}/dashboard`, send("POST", { prompt })),
  data: (id: string, tool: string, args: unknown) => call<unknown>(`/missions/${id}/data/${tool}`, send("POST", args ?? {})),
  logs: (query: [string, string][], key: string) => call<{ services: string[]; entries: LogEntry[] }>(`/logs?${new URLSearchParams(query)}`, { headers: key ? { "X-API-Key": key } : {} }),
  image: (id: string, index: number) => `/api/missions/${id}/frames/${index}/image`,
};
