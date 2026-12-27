import json
from datetime import timedelta

import httpx

from dates import today

CHAT = "/v2/chat/completions"
PLAN = {
    "intent": "add_task",
    "title": "बिजली का bill भरना",
    "day_said": "Kal tak",
    "due": "tomorrow",
    "category": "bill",
    "first_step": "पिछला bill ढूँढो",
    "opening": "Website खोलो",
    "steps": ["amount देखो"],
    "draft": None,
    "name_said": None,
    "lookup": "Pay electricity bill 4401-22-7",
    "noted": "ठीक है, लिख लिया।",
    "answer": None,
}


def answer(plan) -> dict:
    return {
        "choices": [{"message": {"content": json.dumps(plan)}}],
        "usage": {"prompt_tokens": 300, "completion_tokens": 100},
    }


def say(client, text="kal tak bijli ka bill bharna hai"):
    response = client.post("/agent", json={"text": text})
    assert response.status_code == 200
    return response.json()


def test_chore_becomes_a_task_with_steps(client, sarvam_api):
    sarvam_api[CHAT] = answer(PLAN)
    result = say(client)
    task = result["task"]
    assert result["reply"] == PLAN["noted"]
    assert (task["title"], task["category"]) == (PLAN["title"], "bill")
    assert task["due_date"] == str(today() + timedelta(days=1))
    assert [s["text"] for s in task["steps"]] == ["पिछला bill ढूँढो", "Amount देखो"]
    assert client.get("/tasks").json() == [task]


def test_a_day_they_did_not_name_is_left_out(client, sarvam_api):
    made_up = {**PLAN, "day_said": "null", "due": "today"}
    sarvam_api[CHAT] = answer(made_up)
    assert say(client, "bijli ka bill bharna hai")["task"]["due_date"] is None

    # Their words in another script than they typed: the day is read from what they typed.
    sarvam_api[CHAT] = answer({**made_up, "day_said": "कल तक"})
    assert say(client)["task"]["due_date"] == str(today() + timedelta(days=1))

    letter = {"intent": "draft_message", "draft": {"kind": "formal", "text_en": ["Dear Sir"]}}
    sarvam_api["/translate"] = {"translated_text": "छुट्टी"}
    sarvam_api[CHAT] = answer({**PLAN, **letter, "day_said": "2 din", "due": "in 2 days"})
    assert say(client, "2 din ki chutti ke liye mail likho")["task"]["due_date"] is None


def test_bad_json_is_retried_once_with_the_error(client, sarvam_api):
    answers = [answer({**PLAN, "steps": []}), answer(PLAN)]
    sarvam_api[CHAT] = lambda _: answers.pop(0)
    assert say(client)["task"]["title"] == PLAN["title"]
    assert "at least 1 item" in sarvam_api.sent[1].content.decode()


def test_plan_in_the_wrong_language_is_asked_for_again(client, sarvam_api):
    english = {**PLAN, "title": "Pay electricity bill"}
    answers = [answer(english), answer(PLAN)]
    sarvam_api[CHAT] = lambda _: answers.pop(0)
    assert say(client)["task"]["title"] == PLAN["title"]
    assert "must be in Hindi" in sarvam_api.sent[1].content.decode()

    # Better in English than not planned at all
    answers = [answer(english), answer({"nonsense": True})]
    assert say(client)["task"]["title"] == "Pay electricity bill"


def test_chore_is_kept_as_a_note_when_planning_fails(client, sarvam_api):
    sarvam_api[CHAT] = answer({"nonsense": True})
    sarvam_api["/translate"] = {"translated_text": "नोट कर लिया"}
    result = say(client)
    assert result["reply"] == "नोट कर लिया"
    assert result["task"]["title"] == "kal tak bijli ka bill bharna hai"
    assert result["task"]["due_date"] == str(today() + timedelta(days=1))

    sarvam_api[CHAT] = sarvam_api["/translate"] = lambda _: httpx.Response(500)
    assert say(client)["reply"] == "I saved it as a note."


def test_small_talk_makes_no_task(client, sarvam_api):
    chat = {
        "intent": "other",
        "title": None,
        "lookup": None,
        "answer": "बढ़िया! कौन सा काम टल रहा है?",
    }
    sarvam_api[CHAT] = answer({**PLAN, **chat})
    assert say(client, "kaise ho")["task"] is None
    assert client.get("/tasks").json() == []


def test_saathi_never_says_noted_without_saving(client, sarvam_api):
    noted = {**PLAN, "intent": "other", "title": None, "lookup": None, "answer": "नोट किया।"}
    answers = [answer(noted), answer(PLAN)]
    sarvam_api[CHAT] = lambda _: answers.pop(0)
    assert say(client)["task"]["title"] == PLAN["title"]

    sarvam_api[CHAT] = answer({**noted, "title": "UPCL का bill", "answer": "नोट किया। और कुछ?"})
    sarvam_api["/translate"] = {"translated_text": "नोट कर लिया"}
    assert say(client, "UPCL ka bill")["task"]["title"] == "UPCL ka bill"


def test_tasks_and_steps_can_be_finished_and_deleted(client, sarvam_api):
    sarvam_api[CHAT] = answer(PLAN)
    task = say(client)["task"]
    step = client.patch(f"/steps/{task['steps'][0]['id']}", json={"done": True}).json()["steps"][0]
    assert step["done"] is True
    assert client.patch(f"/tasks/{task['id']}", json={"status": "done"}).json()["status"] == "done"
    assert client.patch(f"/tasks/{task['id']}", json={"status": "x"}).status_code == 422
    assert client.delete(f"/tasks/{task['id']}").status_code == 204
    assert client.delete(f"/tasks/{task['id']}").status_code == 404
    assert client.get("/tasks").json() == []
