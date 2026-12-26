import type { ReactNode } from "react";
import type { Severity } from "../lib/api";
import { capital } from "../lib/format";

const icon = (paths: ReactNode) => () => <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths}</svg>;
export const Play = icon(<path d="M6 4.2v11.6L15.5 10z" fill="currentColor" />);
export const Pause = icon(<path d="M6.5 4.5v11M13.5 4.5v11" strokeWidth="3" />);
export const Back = icon(<path d="M12.5 4.5 7 10l5.5 5.5" />);
export const Forward = icon(<path d="M7.5 4.5 13 10l-5.5 5.5" />);
export const Close = icon(<path d="m5 5 10 10M15 5 5 15" />);
export const Boxes = icon(<path d="M3.5 7V3.5H7M13 3.5h3.5V7M16.5 13v3.5H13M7 16.5H3.5V13" />);
export const Paths = icon(<><path d="M4 15.5c4 0 2-6 6-6s2-5 6-5" /><circle cx="4" cy="15.5" r="1.3" fill="currentColor" /></>);

const SHAPES: Record<Severity, string> = {
  critical: "M7 0 14 7 7 14 0 7z", high: "M7 1 14 13H0z", medium: "M1.5 1.5h11v11h-11z", low: "M7 1.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11z",
};
/** Severity is always a shape as well as a colour, so it survives colour blindness and greyscale. */
export const SeverityMark = ({ severity, size = 12 }: { severity: Severity; size?: number }) => (
  <svg className={`mark ${severity}`} width={size} height={size} viewBox="0 0 14 14" role="img" aria-label={capital(severity)}><path d={SHAPES[severity]} /></svg>
);
