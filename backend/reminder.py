"""A chore as a calendar file (.ics), so that the phone's own calendar reminds them of it."""

import re
from datetime import UTC, date, datetime, time, timedelta

import db
from dates import IST


def remind_at(due: date | None, now: datetime) -> datetime:
    """9 AM on the last day, or tomorrow if there is none or it is past."""
    day = due if due and due >= now.date() else now.date() + timedelta(days=1)
    next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return max(datetime.combine(day, time(9), IST), next_hour)  # for today, after 9 AM


def calendar_file(task: db.TaskOut, now: datetime, page: str) -> str:
    start = remind_at(task.due_date, now)
    notes = "\n".join([step.text for step in task.steps if not step.done] + [page])
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Saathi//Saathi//EN",
        "BEGIN:VEVENT",
        # Added twice, it is one event. On another day it is a new one, as iPhones ignore updates.
        f"UID:{task.id}-{start:%Y%m%d%H}@saathi",
        f"DTSTAMP:{utc(now)}",
        f"DTSTART:{utc(start)}",
        f"DTEND:{utc(start + timedelta(minutes=15))}",
        f"SUMMARY:{escape(task.title)}",
        f"DESCRIPTION:{escape(notes)}",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{escape(task.title)}",
        "TRIGGER:PT0S",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
    return "\r\n".join(fold(line) for line in lines)


def utc(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y%m%dT%H%M%SZ}"


def escape(text: str) -> str:
    return re.sub(r"[\r\n]+", r"\\n", re.sub(r"([\\;,])", r"\\\1", text))


def fold(line: str) -> str:
    """A line may have 75 bytes, which is 18 characters of the longest kind."""
    if len(line.encode()) <= 75:
        return line
    return "\r\n ".join(line[i : i + 18] for i in range(0, len(line), 18))
