import type { Severity } from "../lib/api";
import { SEVERITY } from "../lib/format";

/** Severity is always shape plus colour, so it survives colour blindness and greyscale. */
export function Mark({ severity, size = 12 }: { severity: Severity; size?: number }) {
  return (
    <svg className={`mark ${severity}`} width={size} height={size} viewBox="0 0 14 14" role="img" aria-label={SEVERITY[severity].label}>
      <path d={SEVERITY[severity].mark} />
    </svg>
  );
}
