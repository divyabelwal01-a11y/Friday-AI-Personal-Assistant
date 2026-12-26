
"""Natural-language date/time parser for reminders, alarms, tasks and events (English)."""
import re
from datetime import datetime, timedelta

NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45,
             "forty-five": 45, "sixty": 60}
UNIT_SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400, "week": 604800}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                         "august", "september", "october", "november", "december"])}
MONTHS.update({m[:3]: v for m, v in list(MONTHS.items())})
_NUMW = "|".join(sorted(map(re.escape, NUM_WORDS), key=len, reverse=True))
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))

HALF_RE = re.compile(r"\bin\s+half\s+an?\s+hour\b", re.I)
REL_RE = re.compile(rf"\bin\s+(\d+(?:\.\d+)?|{_NUMW})\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b", re.I)
ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DM_RE = re.compile(rf"\b(?:on\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})\b", re.I)
MD_RE = re.compile(rf"\b(?:on\s+)?({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
WD_RE = re.compile(rf"\b(?:(next|this|on)\s+)?({'|'.join(WEEKDAYS)})\b", re.I)
AMPM = r"(a\.?m\.?|p\.?m\.?)"
T1 = re.compile(rf"\b(?:at|by|around)\s+(\d{{1,2}})(?::(\d{{2}}))?\s*{AMPM}?(?![\w:])", re.I)
T1_FOR = re.compile(rf"\b(?:at|by|around|for)\s+(\d{{1,2}})(?::(\d{{2}}))?\s*{AMPM}?(?![\w:])", re.I)
T2 = re.compile(rf"\b(\d{{1,2}}):(\d{{2}})\s*{AMPM}?(?![\w:])", re.I)
T3 = re.compile(rf"\b(\d{{1,2}})\s*{AMPM}(?![\w])", re.I)
WORD_TIMES = [(re.compile(r"\bnoon\b", re.I), 12), (re.compile(r"\bmidnight\b", re.I), 0),
              (re.compile(r"\b(?:this\s+)?evening\b", re.I), 18), (re.compile(r"\b(?:this\s+)?afternoon\b", re.I), 15),
              (re.compile(r"\b(?:this\s+)?morning\b", re.I), 9), (re.compile(r"\btonight\b", re.I), 20)]


def _to24(h, m, ampm):
    h, m = int(h), int(m or 0)
    if m > 59 or h > 23:
        return None
    a = (ampm or "").replace(".", "").lower()
    if a == "pm" and h < 12:
        h += 12
    elif a == "am" and h == 12:
        h = 0
    elif not a and 1 <= h <= 6:  # "at 5" almost always means 5 pm
        h += 12
    return h, m


def _cut(text, spans):
    for s, e in sorted(spans, reverse=True):
        text = text[:s] + " " + text[e:]
    return re.sub(r"\s+", " ", text).strip(" ,.;:-")


def parse_when(text, now=None, bare_for=False):
    """Return (datetime | None, text_without_time_phrases)."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    spans = []
    m = HALF_RE.search(text)
    if m:
        return now + timedelta(minutes=30), _cut(text, [m.span()])
    m = REL_RE.search(text)
    if m:
        q = m.group(1).lower()
        qty = float(q) if q[0].isdigit() else NUM_WORDS[q]
        unit = m.group(2).lower().rstrip("s")
        return now + timedelta(seconds=qty * UNIT_SECONDS[unit]), _cut(text, [m.span()])

    low, date, hm, word_hour = text, None, None, None
    today = now.replace(hour=0, minute=0)
    m = re.search(r"\bday after tomorrow\b", low, re.I)
    if m:
        date = today + timedelta(days=2); spans.append(m.span())
    if not date:
        m = re.search(r"\btomorrow\b", low, re.I)
        if m:
            date = today + timedelta(days=1); spans.append(m.span())
    if not date:
        m = ISO_RE.search(low)
        if m:
            try:
                date = datetime(int(m[1]), int(m[2]), int(m[3])); spans.append(m.span())
            except ValueError:
                pass
    if not date:
        for rx, order in ((DM_RE, "dm"), (MD_RE, "md")):
            m = rx.search(low)
            if m:
                d, mon = (m[1], m[2]) if order == "dm" else (m[2], m[1])
                try:
                    date = datetime(now.year, MONTHS[mon.lower()], int(d))
                    if date < today:
                        date = date.replace(year=now.year + 1)
                    spans.append(m.span()); break
                except ValueError:
                    date = None
    if not date:
        m = WD_RE.search(low)
        if m:
            delta = (WEEKDAYS.index(m[2].lower()) - now.weekday()) % 7
            if delta == 0 and (m[1] or "").lower() == "next":
                delta = 7
            date = today + timedelta(days=delta); spans.append(m.span())
    if not date:
        m = re.search(r"\btoday\b", low, re.I)
        if m:
            date = today; spans.append(m.span())

    for rx in ((T1_FOR if bare_for else T1), T2, T3):
        m = rx.search(low)
        if m:
            hm = _to24(m[1], 0, m[2]) if rx is T3 else _to24(m[1], m[2], m[3])
            if hm:
                spans.append(m.span()); break
    mp = re.search(r"\b(tonight|this evening|evening|afternoon)\b", low, re.I)
    if hm and mp:
        if hm[0] < 12:
            hm = (hm[0] + 12, hm[1])
        if mp[1].lower() == "tonight" and not date:
            date = today
        spans.append(mp.span())
    if not hm:
        for rx, hour in WORD_TIMES:
            m = rx.search(low)
            if m:
                hm = (hour, 0); spans.append(m.span())
                if rx.pattern.endswith("tonight\\b") and not date:
                    date = today
                break
    if not date and not hm:
        return None, text.strip()
    if hm and not date:
        dt = today.replace(hour=hm[0], minute=hm[1])
        if dt <= now:
            dt += timedelta(days=1)
        return dt, _cut(text, spans)
    if date and not hm:
        hm = (9, 0)
    return date.replace(hour=hm[0], minute=hm[1]), _cut(text, spans)
