import json

import httpx
import pytest
from sqlmodel import Session, select
from test_agent import CHAT, answer
from test_sites import ROUTER, add, finds  # noqa: F401

import db

HEAR = "/speech-to-text"
TURN = {"later": False, "now": 1, "wrong_site": False, "reply": "ठीक है।"}
SOUND = {"sound": ("talk.pcm", bytes(64_000), "application/octet-stream")}


@pytest.fixture
def talk(client, sarvam_api):
    """Takes one turn. The fake model gives this answer, and the fake ears hear these words."""

    def talk(task, answers: dict | None = None, hears: str | None = None, **tapped) -> dict:
        sarvam_api[HEAR] = {"transcript": hears, "language_code": "hi-IN"}
        sarvam_api[CHAT] = answer({**TURN, **(answers or {})})
        files = SOUND if hears is not None else None
        response = client.post(f"/tasks/{task['id']}/talk", files=files, data=tapped)
        assert response.status_code == 200, response.text
        return response.json()

    return talk


def chats(sarvam_api) -> list[list[dict]]:
    calls = [json.loads(request.content) for request in sarvam_api.sent if request.url.path == CHAT]
    return [c["messages"] for c in calls if c["model"] == "sarvam-105b-conversations"]


def test_the_talk_leads_through_the_steps(client, sarvam_api, add, talk):  # noqa: F811
    sarvam_api[ROUTER] = finds("Passport Seva")
    task = add("renew passport")
    first = talk(task, {"reply": "पहले bill ढूँढिए।"}, event="start", is_open="true")
    assert (first["reply"], first["over"], first["language_code"]) == (
        "पहले bill ढूँढिए।",
        False,
        "hi-IN",
    )
    rules = chats(sarvam_api)[0][0]["content"]
    assert "Passport Seva is open" in rules and "They are at step 1." in rules

    second = talk(task, {"now": 2}, hears="हो गया", lines=json.dumps(first["lines"]))
    assert second["heard"] == "हो गया"
    assert [step["done"] for step in second["task"]["steps"]] == [True, False]
    assert "पहले bill ढूँढिए।" in str(chats(sarvam_api)[1])
    assert 'The button "Open Passport Seva"' in chats(sarvam_api)[1][0]["content"]

    # Not done after all, and then all done by a tap each
    assert talk(task, {"now": 1}, hears="नहीं, अभी नहीं")["task"]["steps"][0]["done"] is False
    assert talk(task, {"now": 2}, event="next")["over"] is False
    # Leaving the rest for later finishes nothing.
    later = talk(task, {"now": 3, "later": True}, hears="बाकी कल करूँगी")
    assert (later["over"], later["task"]["status"]) == (True, "pending")
    last = talk(task, {"now": 3}, event="next")
    assert (last["over"], last["task"]["status"]) == (True, "done")


def test_the_missing_detail_is_asked_first(client, sarvam_api, add, talk):  # noqa: F811
    sarvam_api[ROUTER] = finds("Bharat Connect", company="electricity")
    task = add("pay electricity bill")
    first = talk(task, event="start")
    question = first["task"]["lookup"]["question"]
    assert first["reply"] == question
    assert chats(sarvam_api) == []

    unclear = talk(task, {"choice": "unclear", "reply": "कौन सी कंपनी?"}, hears="पता नहीं")
    assert unclear["reply"] == "कौन सी कंपनी?"
    assert unclear["task"]["lookup"]["question"] == question
    stopped = talk(task, {"choice": "unclear", "later": True}, hears="बाद में")
    assert (stopped["over"], stopped["task"]["status"]) == (True, "pending")

    both = {"choice": "BESCOM (Bengaluru)", "reply": "बिल देखिए।"}
    chosen = talk(task, both, hears="BESCOM")
    assert (chosen["heard"], chosen["reply"]) == ("BESCOM", "बिल देखिए।")
    lookup = chosen["task"]["lookup"]
    assert lookup["question"] is None
    assert [site["name"] for site in lookup["sites"]] == ["BESCOM (Bengaluru)", "Bharat Connect"]
    names = next(r for r in sarvam_api.sent if r.url.path == HEAR and b"keyterms" in r.content)
    assert b"BESCOM (Bengaluru)" in names.content
    assert b"TGSPDCL (Hyderabad south Telangana)" in names.content  # Sarvam refuses a comma

    # The wrong one was understood, so Saathi asks again. Theirs is not in the list.
    wrong = talk(task, {"wrong_site": True}, hears="यह मेरी कंपनी नहीं है")
    assert wrong["reply"] == wrong["task"]["lookup"]["question"] == question
    other = talk(task, choice="other")
    assert [site["name"] for site in other["task"]["lookup"]["sites"]] == ["Bharat Connect"]
    assert "not in your list" in chats(sarvam_api)[-1][-1]["content"]


def test_the_talk_goes_on_without_a_website(client, sarvam_api, add, talk):  # noqa: F811
    sarvam_api[ROUTER] = httpx.Response(429)
    first = talk(add("visit the tailor"), event="start")
    assert (first["reply"], first["task"]["lookup"]["sites"]) == ("ठीक है।", None)
    assert "website failed" in chats(sarvam_api)[0][-1]["content"]


def test_nothing_said_is_kept_and_numbers_are_hidden(client, sarvam_api, add, talk):  # noqa: F811
    task = add("chai banana hai", lookup=None)
    said = talk(task, hears="मेरा OTP 48 29 10 है")
    assert said["heard"] == "मेरा OTP [number] है"
    assert "48 29 10" not in str(chats(sarvam_api))
    with Session(db.engine) as session:
        assert session.exec(select(db.Cache)).all() == []
        heard = session.exec(select(db.CallLog).where(db.CallLog.product == "saaras:v4")).one()
    assert heard.credits == pytest.approx(2 * 0.49 / 60)  # 2 seconds of sound


def test_only_their_words_end_the_talk_or_change_the_website(client, sarvam_api, add, talk):  # noqa: F811
    sarvam_api[ROUTER] = finds("Bharat Connect", company="electricity")
    task = add("pay BESCOM bill")
    wild = {"wrong_site": True, "later": True}
    first = talk(task, wild, event="start")
    assert (first["over"], first["task"]["lookup"]["question"]) == (False, None)
    assert talk(task, wild, hears="यह गलत है")["task"]["lookup"]["question"]
    assert talk(task, {"later": True, "choice": "unclear"}, hears="बस, रहने दो")["over"] is True


def test_the_page_cannot_send_a_long_talk(client, add):  # noqa: F811
    lines = json.dumps([{"role": "user", "content": "हाँ"}] * 9)
    response = client.post(
        f"/tasks/{add('chai banana hai', lookup=None)['id']}/talk", data={"lines": lines}
    )
    assert response.status_code == 422


def test_silence_gets_no_answer(client, sarvam_api, add, talk):  # noqa: F811
    task = add("chai banana hai", lookup=None)
    silence = talk(task, hears=" ")
    assert (silence["heard"], silence["reply"], silence["lines"]) == ("", "", [])
    assert chats(sarvam_api) == []


def test_a_turn_the_model_got_wrong_is_tried_twice(client, sarvam_api, add):  # noqa: F811
    task = add("chai banana hai", lookup=None)
    sarvam_api[CHAT] = answer({**TURN, "now": 9})
    response = client.post(f"/tasks/{task['id']}/talk")
    assert (response.status_code, len(chats(sarvam_api))) == (502, 2)
