"""What matters once strangers can open the page."""

import pytest

import sarvam
from conftest import log_in
from tests.test_agent import CHAT, PLAN, answer, say

PHOTO = {"photo": ("bill.png", b"png", "image/png")}
DRAFT = {"kind": "casual", "to": "चाचा", "to_en": "Chacha", "text_en": "Happy birthday!"}


@pytest.mark.parametrize(
    "method, url, body",
    [
        ("PATCH", "/tasks/1", {"json": {"status": "done"}}),
        ("DELETE", "/tasks/1", {}),
        ("PATCH", "/steps/1", {"json": {"done": True}}),
        ("POST", "/draft", {"json": {"draft_id": 1, "lang": "hi-IN"}}),
        ("POST", "/doc", {"files": PHOTO, "data": {"task_id": 1}}),
    ],
)
def test_strangers_cannot_see_or_change_a_task(client, sarvam_api, method, url, body):
    sarvam_api[CHAT] = answer({**PLAN, "intent": "draft_message", "draft": DRAFT})
    sarvam_api["/translate"] = {"translated_text": "जन्मदिन मुबारक हो!"}
    mine = say(client)["task"]
    assert (mine["id"], mine["steps"][0]["id"], mine["draft"]["id"]) == (1, 1, 1)
    calls = len(sarvam_api.sent)

    stranger = log_in("stranger@example.com")
    assert client.get("/tasks", headers=stranger).json() == []
    assert client.request(method, url, headers=stranger, **body).status_code == 404
    assert len(sarvam_api.sent) == calls
    assert client.get("/tasks").json() == [mine]


def test_daily_limit_stops_calls_to_sarvam(client, sarvam_api, monkeypatch):
    sarvam_api["/text-to-speech/stream"] = lambda _: sarvam.httpx.Response(200, content=b"mp3")
    monkeypatch.setattr(sarvam, "DAILY_CREDITS", 0.01)
    line = {"text": "ठीक है, लिख लिया।"}
    assert client.post("/speak", json=line).status_code == 200
    assert client.get("/usage").json() == {
        "last_24_hours": 0.03,
        "daily_limit": 0.01,
        "in_total": 0.03,
    }
    refused = client.post("/speak", json=line)
    assert "today" in refused.json()["detail"]
    assert len(sarvam_api.sent) == 1


def test_a_page_on_another_address_may_call(client):
    asked = {"Origin": "https://saathi.example", "Access-Control-Request-Method": "PATCH"}
    asked["Access-Control-Request-Headers"] = "content-type,authorization"
    allowed = client.options("/tasks/1", headers=asked)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "*"
    assert "authorization" in allowed.headers["access-control-allow-headers"]
