"""Small natural-language date/time parser ("by Sunday", "in 2 hours", "tomorrow at 5pm")."""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta

WEEKDAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
            "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
            "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_MO = "|".join(MONTHS)


def _cut(s: str, m: re.Match) -> str:
    return (s[:m.start()] + " " + s[m.end():])


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"(?i)\b(by|on|at|before|due|until|for|to)\s*$", "", s).strip()
    s = re.sub(r"(?i)^(by|on|at|before|due|until)\s+", "", s).strip()
    return s.strip(" ,.;")


def parse_when(text: str, now: datetime | None = None, default_time: time = time(23, 59)
               ) -> tuple[datetime | None, str]:
    """Return (datetime or None, text with the date expression removed)."""
    now = now or datetime.now()
    s = text
    low = s.lower()
    date = None
    exact: datetime | None = None
    explicit_clock: time | None = None

    m = re.search(r"\bin\s+(\d+|an?|half an)\s*(min(?:ute)?s?|hours?|hrs?|days?|weeks?)\b", low)
    if m:
        n = {"a": 1, "an": 1, "half an": 0.5}.get(m.group(1)) or int(m.group(1))
        unit = m.group(2)
        if unit.startswith("min"):
            exact = now + timedelta(minutes=n)
        elif unit.startswith(("hour", "hr")):
            exact = now + timedelta(hours=n)
        elif unit.startswith("day"):
            exact = now + timedelta(days=n)
            date = exact.date()
            exact = None
        else:
            date = (now + timedelta(weeks=n)).date()
        low = _cut(low, m); s = _cut(s, m)
    if exact is None and date is None:
        m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low)
        if m:
            try:
                date = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
                low = _cut(low, m); s = _cut(s, m)
            except ValueError:
                pass
    if exact is None and date is None:
        m = re.search(rf"\b({_MO})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", low) or None
        md = None
        if m:
            md = (MONTHS[m.group(1)], int(m.group(2)))
        else:
            m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MO})[a-z]*\b", low)
            if m:
                md = (MONTHS[m.group(2)], int(m.group(1)))
        if m and md:
            try:
                d = datetime(now.year, md[0], md[1]).date()
                if d < now.date():
                    d = datetime(now.year + 1, md[0], md[1]).date()
                date = d
                low = _cut(low, m); s = _cut(s, m)
            except ValueError:
                pass
    if exact is None and date is None:
        for pat, fn in (
            (r"\bday after tomorrow\b", lambda: now.date() + timedelta(days=2)),
            (r"\btomorrow\b", lambda: now.date() + timedelta(days=1)),
            (r"\btonight\b", lambda: now.date()),
            (r"\btoday\b", lambda: now.date()),
            (r"\b(?:end of (?:the )?week|this weekend)\b", lambda: now.date() + timedelta(days=(4 - now.weekday()) % 7)),
            (r"\bnext week\b", lambda: now.date() + timedelta(days=7 - now.weekday())),
            (r"\b(?:eod|end of (?:the )?day)\b", lambda: now.date()),
        ):
            m = re.search(pat, low)
            if m:
                date = fn()
                if "tonight" in pat:
                    explicit_clock = time(20, 0)
                low = _cut(low, m); s = _cut(s, m)
                break
    if exact is None and date is None:
        m = re.search(rf"\b(?:(next|this)\s+)?({_WD})\b", low)
        if m:
            wd = WEEKDAYS[m.group(2)]
            delta = (wd - now.weekday()) % 7
            if delta == 0 and m.group(1) != "this":
                delta = 7
            if m.group(1) == "next" and delta < 7 and delta != 0 and wd <= now.weekday():
                delta += 0
            date = now.date() + timedelta(days=delta)
            low = _cut(low, m); s = _cut(s, m)
    # clock time
    m = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low) or \
        re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\b()", low) or \
        re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b()", low)
    if m:
        hh = int(m.group(1)); mm = int(m.group(2) or 0); ap = m.group(3)
        if ap == "pm" and hh < 12:
            hh += 12
        if ap == "am" and hh == 12:
            hh = 0
        if 0 <= hh < 24:
            explicit_clock = time(hh, mm)
            low = _cut(low, m); s = _cut(s, m)
    if exact is not None:
        return exact.replace(second=0, microsecond=0), _clean(s)
    if date is None and explicit_clock is None:
        return None, _clean(text)
    if date is None:
        d = datetime.combine(now.date(), explicit_clock)
        if d <= now:
            d += timedelta(days=1)
        return d, _clean(s)
    return datetime.combine(date, explicit_clock or default_time), _clean(s)


def human(dt: datetime | str | None, now: datetime | None = None) -> str:
    if dt is None or dt == "":
        return "no date"
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return dt
    now = now or datetime.now()
    d = (dt.date() - now.date()).days
    clock = "" if (dt.hour, dt.minute) == (23, 59) else dt.strftime(" %H:%M")
    if d == 0:
        return "today" + clock
    if d == 1:
        return "tomorrow" + clock
    if d == -1:
        return "yesterday" + clock
    if 1 < d < 7:
        return dt.strftime("%A") + clock
    return dt.strftime("%d %b %Y") + clock
