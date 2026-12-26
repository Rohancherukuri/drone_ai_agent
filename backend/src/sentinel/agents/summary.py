"""One-sentence summary of a mission, plus a line for each patrol."""

from __future__ import annotations

from datetime import timedelta

from ..core.config import Site
from ..domain.models import SEVERITIES, Alert, Entity, Event, FrameRecord
from ..logs import get_logger
from .llm import Models, invented_numbers, strip_thinking

log = get_logger(__name__)
PATROL_GAP = timedelta(minutes=5)


def join(parts: list[str]) -> str:
    """Join phrases as "a, b and c"."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def lower_first(text: str) -> str:
    """Lower the first letter, for use mid-sentence."""
    return text[:1].lower() + text[1:]


def segments(frames: list[FrameRecord], events: list[Event], alerts: list[Alert], site: Site) -> list[dict]:
    """Split the footage wherever the drone was docked and describe each stretch."""
    groups: list[list[FrameRecord]] = []
    for f in frames:
        if groups and f.ts - groups[-1][-1].ts <= PATROL_GAP:
            groups[-1].append(f)
        else:
            groups.append([f])
    result = []
    for g in groups:
        first, last = g[0], g[-1]
        inside = lambda x, a=first.index, b=last.index: a <= x.frame <= b  # noqa: E731
        texts = [a.text.rstrip(".") for a in alerts if inside(a)] or [e.text for e in events if inside(e) and e.kind in ("entered", "left", "spotted")][:2]
        result.append({"from": first.ts.astimezone(site.tz).isoformat(), "to": last.ts.astimezone(site.tz).isoformat(),
                       "first_frame": first.index, "last_frame": last.index, "alerts": sum(map(inside, alerts)),
                       "text": ". ".join(texts) + "." if texts else "Movement only, nothing was identified." if any(f.degraded for f in g) else "Nothing to report."})
    return result


def template(entities: list[Entity], alerts: list[Alert], site: Site) -> str:
    """The summary without a language model. Always true to the log, if a little stiff."""
    if not entities and not alerts:
        return f"Nothing was seen at {site.name} during this footage."
    parts = []
    for category, word in (("vehicle", "vehicle"), ("person", "person sighting"), ("item", "item")):
        if n := sum(e.category == category for e in entities):
            parts.append(f"{n} {word}{'s' * (n > 1)}")
    text = f"The drone logged {join(parts)} at {site.name}" if parts else f"The drone watched {site.name}"
    if repeat := next((e for e in entities if e.entries >= 2), None):
        text += f", including a {lower_first(repeat.name)} that entered {'twice' if repeat.entries == 2 else f'{repeat.entries} times'}"
    ranked = sorted(alerts, key=lambda a: (-SEVERITIES.index(a.severity), a.ts))
    serious = [a for a in ranked if a.severity in ("high", "critical")]
    if serious:
        shown = join([lower_first(a.text.rstrip(".").replace(", ", " at ")) for a in serious[:3]])
        count = f"{len(alerts)} alerts, most seriously" if len(alerts) > 1 else "an alert for"
        return f"{text}, and raised {count} a {shown}.".replace(" a smoke", " smoke")
    return f"{text}, and raised {len(alerts)} minor alert{'s' * (len(alerts) != 1)}." if alerts else f"{text}, with no alerts."


PROMPT = """Summarise a security drone's footage of {site} in ONE sentence of at most 45 words, for the property owner.
Lead with what matters most. Use only these facts and copy times and counts exactly. Do not add anything.

{facts}"""


def unidentified(frames: list[FrameRecord]) -> str:
    """The summary when no vision model could look. "Nothing was seen" would be a false all-clear."""
    moved = sum(bool(f.detections) for f in frames)
    return (f"Movement was picked up in {moved} of {len(frames)} frames, but no vision model was available, "
            "so people, vehicles and incidents could not be identified.")


class Summariser:
    """Writes the one-sentence summary."""

    def __init__(self, models: Models, site: Site) -> None:
        self.models, self.site = models, site

    async def summarise(self, entities: list[Entity], alerts: list[Alert], frames: list[FrameRecord]) -> tuple[str, str]:
        """Returns the sentence and who wrote it."""
        if frames and not (entities or alerts) and any(f.degraded for f in frames):
            return unidentified(frames), "template"
        plain = template(entities, alerts, self.site)
        if not (entities or alerts) or not await self.models.available():
            return plain, "template"
        facts = [f"Alert ({a.severity}): {a.text}" for a in alerts]
        facts += [f"Seen: {e.name}, separate visits {e.sightings}, entries {e.entries}, zones {', '.join(map(self.site.zone_name, e.zones))}" for e in entities[:40]]
        facts += [f"Totals: {len(alerts)} alerts, {len(entities)} objects"]
        try:
            reply = await self.models.chat().ainvoke(PROMPT.format(site=self.site.name, facts="\n".join(facts)))
            text = " ".join(strip_thinking(reply.text).split())
        except Exception as exc:
            log.warning("Summary model failed", error=str(exc))
            return plain, "template"
        if not text or len(text) > 500 or invented_numbers(text, [*facts, self.site.name]):
            log.warning("Summary failed the fact check, using the template instead")
            return plain, "template"
        return text, self.models.s.llm_model
