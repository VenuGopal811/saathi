from datetime import date, datetime

from conftest import log_in
from test_agent import CHAT, PLAN, answer, say

from dates import IST
from reminder import remind_at


def test_task_becomes_a_calendar_file(client, sarvam_api):
    title = ", ".join(["बिजली का bill भरना"] * 3)
    sarvam_api[CHAT] = answer({**PLAN, "title": title, "due": "in 9 days"})
    task = say(client)["task"]
    where = f"/tasks/{task['id']}/calendar"
    link = client.post(where, headers={"origin": "https://saathi.example"}).json()

    del client.headers["Authorization"]  # a link that a phone opens carries no login
    file = client.get(link)
    assert file.headers["content-type"] == "text/calendar; charset=utf-8"
    assert all(len(line) <= 75 for line in file.content.split(b"\r\n"))
    lines = file.text.replace("\r\n ", "").split("\r\n")
    assert "SUMMARY:" + title.replace(",", "\\,") in lines
    assert f"DTSTART:{task['due_date'].replace('-', '')}T033000Z" in lines  # 9 AM in India
    assert "DESCRIPTION:पिछला bill ढूँढो\\nAmount देखो\\nhttps://saathi.example" in lines

    assert client.get("/calendar/guess.ics").status_code == 404
    assert client.post(where, headers=log_in("ravi@example.com")).status_code == 404


def test_reminders_never_come_too_late():
    now = datetime(2026, 12, 28, 18, 40, tzinfo=IST)
    nine = datetime(2026, 12, 29, 9, tzinfo=IST)
    assert remind_at(date(2027, 1, 5), now) == datetime(2027, 1, 5, 9, tzinfo=IST)
    assert remind_at(now.date(), now) == datetime(2026, 12, 28, 19, tzinfo=IST)
    assert remind_at(None, now) == remind_at(date(2026, 12, 1), now) == nine
