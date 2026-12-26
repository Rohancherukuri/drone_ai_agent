/** What the person is looking at. One object and one place at most, shared by every panel. */
import { createContext, useContext } from "react";
import type { Severity } from "./api";

export type Tab = "Briefing" | "Alerts" | "Log" | "Objects" | "Ask";
export interface Filters { q: string; object: string; color: string; zone: string; from: string; to: string }
export const NO_FILTERS: Filters = { q: "", object: "", color: "", zone: "", from: "", to: "" };

export interface Focus {
  entity: string | null; setEntity: (id: string | null) => void;
  zone: string | null; setZone: (id: string | null) => void;
  severity: Severity | null; setSeverity: (s: Severity | null) => void;
  /** Move to a frame and show it. */
  goTo: (index: number, entity?: string | null) => void;
  openTab: (tab: Tab) => void;
  search: (filters: Partial<Filters>) => void;
}
export const FocusContext = createContext<Focus | null>(null);
export const useFocus = () => useContext(FocusContext)!;
