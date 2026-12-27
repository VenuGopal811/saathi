"""Turns a spoken due phrase into a real date. The model only labels the phrase."""

import calendar
import re
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

DAYS = {
    "today": 0, "tonight": 0, "aaj": 0, "आज": 0,
    "tomorrow": 1, "kal": 1, "कल": 1,
    "parso": 2, "parson": 2, "परसों": 2, "परसो": 2,
}  # fmt: skip
WEEKDAYS = {
    word: number
    for number, words in enumerate(
        [
            "monday mon somvar somwar सोमवार",
            "tuesday tue mangalvar mangalwar मंगलवार",
            "wednesday wed budhvar budhwar बुधवार",
            "thursday thu guruvar guruwar गुरुवार बृहस्पतिवार",
            "friday fri shukravar shukrawar शुक्रवार",
            "saturday sat shanivar shaniwar शनिवार",
            "sunday sun ravivar raviwar itvar itwar रविवार इतवार",
        ]
    )
    for word in words.split()
}
MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
MONTHS |= {name.lower(): i for i, name in enumerate(calendar.month_abbr) if name}


def today() -> date:
    return datetime.now(IST).date()


def in_words(day: date, today: date) -> str:
    """For the model, so that it never has to work out a day."""
    days = (day - today).days
    if days < 0:
        return "was due yesterday" if days == -1 else f"was due {-days} days ago"
    if days < 2:
        return ("due today", "due tomorrow")[days]
    return f"due on {day:%A}" if days < 7 else f"due on {day.day} {day:%B}"


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def resolve_due(phrase: str | None, today: date) -> date | None:
    text = (phrase or "").lower().strip()
    words = re.findall(r"[^\s,.!?।]+", text)

    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        return _date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):  # Indian order: day first
        return _date(int(m[3]), int(m[2]), int(m[1]))

    if "day after tomorrow" in text:
        return today + timedelta(days=2)
    if "end of month" in text or "end of the month" in text or "month end" in text:
        return today.replace(day=calendar.monthrange(today.year, today.month)[1])
    if m := re.search(r"(\d{1,3})\s*(days?|din|दिन|weeks?|hafte|हफ्ते)", text):
        in_weeks = m[2].startswith(("week", "haft", "हफ"))
        return today + timedelta(days=int(m[1]) * (7 if in_weeks else 1))
    if "next week" in text:
        return today + timedelta(days=7)

    for word in words:
        if word in DAYS:
            return today + timedelta(days=DAYS[word])
        if word in WEEKDAYS:  # always the next one, never today
            return today + timedelta(days=(WEEKDAYS[word] - today.weekday() - 1) % 7 + 1)

    month = next((MONTHS[w] for w in words if w in MONTHS), None)
    # A lone number is a day only next to a month, so "5 kilo chawal" has no date.
    pattern = r"(\d{1,2})(st|nd|rd|th)?" if month or len(words) == 1 else r"(\d{1,2})(st|nd|rd|th)"
    day = next((int(m[1]) for w in words if (m := re.fullmatch(pattern, w))), None)
    if day is None:
        return None
    year = next((int(w) for w in words if re.fullmatch(r"\d{4}", w)), None)
    if month and year:
        return _date(year, month, day)
    # The next time this day comes round, up to a leap year away.
    for ahead in range(49):
        index = today.month - 1 + ahead
        found = _date(today.year + index // 12, index % 12 + 1, day)
        if found and found >= today and month in (None, found.month):
            return found
    return None
