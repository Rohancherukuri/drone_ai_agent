"""Answers questions straight from the index, without a language model.

It reads the question into a filter (object, colour, place, time) and an intent, then queries.
Also used to resolve follow-ups such as "and at the garage?".
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, time, timedelta

from pydantic import BaseModel

from ..core.config import Site
from ..domain.models import SEVERITIES, Alert, Category, Entity, Event
from ..perception.text import TextPerception
from ..perception.vocabulary import CATEGORY_WORDS, find_activity, find_category, find_color, find_make, has
from ..storage.repository import Repository
from .summary import join, lower_first


class Question(BaseModel):
    """A question reduced to an intent and a filter."""

    intent: str = "find"
    category: Category | None = None
    label: str | None = None  # set when the question is narrower than the category
    color: str | None = None
    make: str | None = None
    activity: str | None = None
    zone: str | None = None
    start: time | None = None
    end: time | None = None
    severity: str | None = None
    kind: str | None = None  # entered or left


class Answer(BaseModel):
    """An answer, the frames that support it, and who wrote it."""

    text: str
    frames: list[int] = []
    by: str = "index"
    question: Question | None = None


INTENTS = (
    ("advice", r"\b(should (?:i|we)|recommend|advice|what (?:do|to) (?:i|we)? ?do|next steps?|priorit)"),
    ("objects", r"\b(what|which|list|all)\b.*\b(objects?|things)\b|\bwhat (?:was|were|did you) (?:seen|see|spotted|in the (?:video|footage))"),
    ("summary", r"\b(summar|overview|recap|what happened|anything happen)"),
    ("alerts", r"\b(alerts?|alarms?|incidents?|suspicious|unusual|threats?|dangerous|wrong|concern|security issues?|block\w*)"),
    ("drone", r"\b(battery|altitude|how high|signal|telemetry|link quality)"),
    ("count", r"\b(how many|how often|number of|count|times)\b"),
    ("when", r"\b(when|what time|first|last)\b"),
)
PERIODS = {"midnight": (time(0), time(0, 59)), "overnight": (time(0), time(5, 59)), "early morning": (time(4), time(7, 59)),
           "morning": (time(6), time(11, 59)), "noon": (time(12), time(12, 59)), "midday": (time(12), time(12, 59)),
           "afternoon": (time(12), time(17, 59)), "evening": (time(18), time(21, 59)), "tonight": (time(18), time(23, 59)),
           "night": (time(22), time(5, 59))}
CLOCK = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"


def _clock(match: tuple[str | None, ...]) -> time | None:
    """Turn "2", "30", "pm" into a time, or None if it is not a real one."""
    hour, minute = int(match[0] or 0), int(match[1] or 0)
    if match[2] == "pm" and hour < 12:
        hour += 12
    if match[2] == "am" and hour == 12:
        hour = 0
    return time(hour, minute) if hour < 24 and minute < 60 else None


def parse(text: str, site: Site, previous: Question | None = None) -> Question:
    """Read a question. A follow-up such as "and at the garage?" inherits from `previous`."""
    t = text.lower().strip()
    q = Question()
    q.intent = next((name for name, pattern in INTENTS if re.search(pattern, t)), "find")
    if make := find_make(t):
        q.make, q.category = make, "vehicle"
    if found := find_category(t):
        q.category = found[0]
        generic = {"vehicle", "person", "item", "animal"}
        q.label = found[1] if found[1] not in generic else None
        if found[1] == "truck":
            q.label = None if q.make else "truck"
    q.color, q.activity = find_color(t), find_activity(t)
    q.zone = TextPerception(site).zone_in(t)
    q.severity = next((s for s in SEVERITIES if has(s, t)), None)
    q.kind = "entered" if re.search(r"\b(enter|came in|come in|arriv|entr(?:y|ies))", t) else "left" if re.search(r"\b(left|leave|exit|depart)", t) else None
    if q.category == "item":
        q.kind = None  # in "who left the backpack", nobody left the property
    if q.kind:
        q.activity = None
    if m := re.search(rf"(?:between|from)\s+{CLOCK}\s+(?:and|to|until)\s+{CLOCK}", t):
        q.start, q.end = _clock(m.groups()[:3]), _clock(m.groups()[3:])
    elif m := re.search(rf"\b(after|since|before|until|at|around)\s+{CLOCK}(?=\b|$)", t):
        moment = _clock(m.groups()[1:])
        if moment and m.group(1) in ("after", "since"):
            q.start = moment
        elif moment and m.group(1) in ("before", "until"):
            q.end = moment
        elif moment:
            base = datetime.combine(datetime(2000, 1, 2), moment)
            q.start, q.end = (base - timedelta(minutes=5)).time(), (base + timedelta(minutes=5)).time()
            if moment < time(0, 5):
                q.start = time(0)
    else:
        for word, (a, b) in PERIODS.items():
            if has(word, t):
                q.start, q.end = a, b
                break
    if previous and re.match(r"(and|what about|how about|only|just|then)\b|.*\b(it|its|they|them|that|those|he|she)\b", t):
        for name in ("category", "label", "color", "make", "zone", "start", "end", "activity", "kind"):
            if getattr(q, name) is None and not (name in ("label", "color", "make") and q.category and q.category != previous.category):
                setattr(q, name, getattr(previous, name))
        if q.intent == "find" and re.match(r"(and|what about|how about|only|just)\b", t):
            q.intent = previous.intent
    return q


class IndexAnswers:
    """Answers a parsed question with queries and plain templates."""

    def __init__(self, repo: Repository, site: Site) -> None:
        self.repo, self.site = repo, site

    def _time(self, ts: datetime) -> str:
        """Format a moment as HH:MM in site time."""
        return ts.astimezone(self.site.tz).strftime("%H:%M")

    def _in_window(self, ts: datetime, q: Question) -> bool:
        """Whether a moment is inside the asked-about hours, which may cross midnight."""
        t = ts.astimezone(self.site.tz).time()
        start, end = q.start or time(0), q.end.replace(second=59) if q.end else time(23, 59, 59)
        return start <= t <= end if start <= end else t >= start or t <= end

    def _entity_fits(self, e: Entity, q: Question) -> bool:
        """Whether an object matches the category, label, colour and make asked for."""
        name = e.name.lower()
        label_ok = q.label is None or q.label in name or (q.label in ("truck", "pickup truck") and e.make_model in ("Ford F150", "Toyota Hilux", "Tata Ace")) \
            or (q.label == "van" and e.make_model == "Ford Transit") or (q.label == "car" and e.make_model in ("Honda City", "Tesla Model"))
        return ((q.category is None or e.category == q.category) and label_ok and (q.color is None or e.color == q.color)
                and (q.make is None or e.make_model == q.make))

    @staticmethod
    def _subject(q: Question, plural: bool = True) -> str:
        """Words for what was asked about, e.g. "blue trucks"."""
        noun = q.make or q.label or {"person": "person", "vehicle": "vehicle", "item": "item", "hazard": "fire or smoke", "animal": "animal"}.get(q.category or "", "object")
        if noun == "person" and plural:
            noun = "people"
        elif plural and not q.make and noun not in ("smoke", "fire", "fire or smoke"):
            noun += "s"
        return " ".join(p for p in (q.color, noun) if p)

    def _where(self, q: Question) -> str:
        """Words for the place and hours asked about."""
        parts = [f"at {self.site.zone_name(q.zone)}"] if q.zone else []
        if q.start and q.end:
            parts.append(f"between {q.start:%H:%M} and {q.end:%H:%M}")
        elif q.start:
            parts.append(f"after {q.start:%H:%M}")
        elif q.end:
            parts.append(f"before {q.end:%H:%M}")
        return " " + " ".join(parts) if parts else ""

    async def answer(self, mission: str, text: str, previous: Question | None = None) -> Answer:
        """Answer a question about one mission."""
        q = parse(text, self.site, previous)
        entities, events, alerts = await self.repo.entities(mission), await self.repo.events(mission), await self.repo.alerts(mission)
        picked = {"objects": self._objects, "alerts": self._alerts, "advice": self._advice, "count": self._count}.get(q.intent)
        if q.intent == "summary" and not (q.zone or q.start or q.end or q.category):
            m = await self.repo.mission(mission)
            answer = Answer(text=(m and m.summary) or "The summary is written when the footage ends. Ask again shortly.",
                            frames=[a.frame for a in alerts if a.severity in ("high", "critical")][:8])
        elif q.intent == "drone":
            answer = await self._drone(mission, q)
        elif picked:
            answer = picked(q, entities, events, alerts)
        elif q.category or q.color or q.make or q.zone or q.activity or q.kind or q.start or q.end:
            answer = self._log(q, entities, events, alerts)
        else:
            answer = await self._search(mission, text)
        answer.question = q
        return answer

    def _objects(self, q: Question, entities: list[Entity], events: list[Event], alerts: list[Alert]) -> Answer:
        """List what was seen, grouped by kind."""
        fits = [e for e in entities if self._entity_fits(e, q) and (not q.zone or q.zone in e.zones)
                and (not (q.start or q.end) or self._in_window(e.first_seen, q) or self._in_window(e.last_seen, q))]
        if not fits:
            return Answer(text=f"No objects were logged{self._where(q)}.")
        groups: dict[str, list[Entity]] = {}
        for e in fits:
            groups.setdefault(e.category, []).append(e)
        lines = []
        for category, title in (("vehicle", "Vehicles"), ("person", "People"), ("item", "Items"), ("hazard", "Hazards"), ("animal", "Animals")):
            names: dict[str, int] = {}
            for e in groups.get(category, []):
                names[lower_first(e.name)] = names.get(lower_first(e.name), 0) + 1
            if names:
                lines.append(f"{title}: {', '.join(n + (f' ({c} sightings)' if c > 1 else '') for n, c in names.items())}.")
        return Answer(text=" ".join(lines), frames=[e.frames[0] for e in fits if e.frames][:12])

    def _alerts(self, q: Question, entities: list[Entity], events: list[Event], alerts: list[Alert]) -> Answer:
        """List matching alerts, most serious first."""
        kept = [a for a in alerts if (not q.zone or a.zone == q.zone) and (not q.severity or a.severity == q.severity) and self._in_window(a.ts, q)]
        if q.category:
            ids = {e.id for e in entities if self._entity_fits(e, q)}
            kept = [a for a in kept if a.entity_id in ids]
        if not kept:
            return Answer(text=f"No {q.severity + ' ' if q.severity else ''}alerts{self._where(q)}.")
        kept.sort(key=lambda a: (-SEVERITIES.index(a.severity), a.ts))
        shown = " ".join(f"{a.severity.capitalize()}: {a.text}" for a in kept[:6])
        rest = f" There are {len(kept) - 6} more." if len(kept) > 6 else ""
        return Answer(text=f"{len(kept)} alert{'s' * (len(kept) != 1)}{self._where(q)}. {shown}{rest}", frames=[a.frame for a in kept[:12]])

    def _advice(self, q: Question, entities: list[Entity], events: list[Event], alerts: list[Alert]) -> Answer:
        """Say what to do about the most serious open alerts."""
        still_open = [a for a in alerts if a.status == "open" and (not q.zone or a.zone == q.zone)]
        if not still_open:
            return Answer(text="Nothing needs action. There are no open alerts.")
        still_open.sort(key=lambda a: (-SEVERITIES.index(a.severity), a.ts))
        text = " ".join(f"{a.text} {(a.review.action if a.review else a.recommendation)}" for a in still_open[:3])
        return Answer(text=f"Start with the most serious open alerts. {text}", frames=[a.frame for a in still_open[:3]])

    def _count(self, q: Question, entities: list[Entity], events: list[Event], alerts: list[Alert]) -> Answer:
        """Count entries for a named vehicle, or appearances for anything else."""
        fits = [e for e in entities if self._entity_fits(e, q)]
        ids = {e.id for e in fits}
        specific = bool(q.color or q.make)
        if q.kind or (specific and q.category == "vehicle"):
            kind = q.kind or "entered"
            hits = [e for e in events if e.kind == kind and e.entity_id in ids and self._in_window(e.ts, q)]
            times = [self._time(e.ts) for e in hits]
            verb = {"entered": "entered", "left": "left"}[kind]
            if not hits:
                return Answer(text=f"No {self._subject(q)} {verb}{self._where(q)}.")
            count = {1: "once", 2: "twice"}.get(len(hits), f"{len(hits)} times")
            return Answer(text=f"{self._subject(q, False)[:1].upper()}{self._subject(q, False)[1:]} {verb} {count}{self._where(q)}, at {join(times)}.", frames=[e.frame for e in hits])
        seen = [e for e in events if e.entity_id in ids and self._in_window(e.ts, q) and (not q.zone or e.zone == q.zone) and (not q.activity or q.activity in e.text)]
        found = [e for e in fits if e.id in {x.entity_id for x in seen}]
        first = [next(x.frame for x in seen if x.entity_id == e.id) for e in found]
        note = " People are counted per appearance, so one person seen on two patrols counts twice." if q.category == "person" and found else ""
        tally = Counter(lower_first(e.name) for e in found)
        names = f": {join([n + (f' ({c} appearances)' if c > 1 else '') for n, c in tally.most_common(8)])}" if found else ""
        return Answer(text=f"{len(found)} {self._subject(q, len(found) != 1)}{self._where(q)}{names}.{note}", frames=first[:12])

    def _log(self, q: Question, entities: list[Entity], events: list[Event], alerts: list[Alert]) -> Answer:
        """Quote the log entries and alerts that match."""
        ids = {e.id for e in entities if self._entity_fits(e, q)}
        hits = [e for e in events if e.entity_id in ids and self._in_window(e.ts, q) and (not q.zone or e.zone == q.zone)
                and (not q.kind or e.kind == q.kind) and (not q.activity or q.activity in e.text)]
        related = [] if q.kind else [a for a in alerts if self._in_window(a.ts, q) and (not q.zone or a.zone == q.zone) and (a.entity_id in ids or not q.category)
                   and (not q.activity or q.activity in a.why + a.text.lower())]
        if not hits and not related:
            return Answer(text=f"Nothing in the log matches {self._subject(q)}{self._where(q)}.")
        lines = [f"{e.text}, {self._time(e.ts)}." for e in hits[:8]]
        more = f" {len(hits) - 8} more log entries match." if len(hits) > 8 else ""
        flagged = " Alerts: " + " ".join(a.text for a in related[:3]) if related else ""
        return Answer(text=" ".join(lines) + more + flagged if lines else flagged.strip(), frames=sorted({*(e.frame for e in hits[:8]), *(a.frame for a in related[:3])}))

    async def _drone(self, mission: str, q: Question) -> Answer:
        """Report battery, altitude and link quality."""
        rows = [(f, f.telemetry) for f in await self.repo.frames(mission, limit=5000) if f.telemetry and self._in_window(f.ts, q)]
        if not rows:
            return Answer(text=f"There is no telemetry{self._where(q)}.")
        (low, at_low), (last, at_last) = min(rows, key=lambda r: r[1].battery_pct), rows[-1]
        heights = [t.alt_m for _, t in rows]
        return Answer(text=f"Battery was lowest at {at_low.battery_pct:.0f}% ({self._time(low.ts)}) and last read {at_last.battery_pct:.0f}%. "
                           f"The drone flew between {min(heights):.0f} and {max(heights):.0f} m. Weakest link quality was {min(t.link_pct for _, t in rows):.0f}%.",
                      frames=[low.index, last.index])

    async def _search(self, mission: str, text: str) -> Answer:
        """Fall back to searching frame descriptions."""
        found = await self.repo.frames(mission, text=text, limit=5)
        if not found:
            return Answer(text="Nothing in the footage matches that.")
        found.sort(key=lambda f: f.index)
        return Answer(text="These frames are the closest match. " + " ".join(f"{self._time(f.ts)}: {f.caption}." for f in found[:3]), frames=[f.index for f in found])


# Kept here so the assistant's tool descriptions and the parser agree on names.
OBJECT_WORDS = ", ".join(sorted(w for words in CATEGORY_WORDS.values() for w in words))
