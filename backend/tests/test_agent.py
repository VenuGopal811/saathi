import json
from datetime import timedelta

import httpx

from dates import today

CHAT = "/v2/chat/completions"
PLAN = {
    "intent": "add_task",
    "title": "बिजली का bill भरना",
    "due": "tomorrow",
    "category": "bill",
    "steps": [
        {"text": "पिछला bill ढूँढो", "action": "none"},
        {"text": "Amount देखो", "action": "none"},
    ],
    "draft": None,
    "lookup": "Pay electricity bill 4401-22-7",
    "reply": "ठीक है, लिख लिया।",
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
    assert result["reply"] == PLAN["reply"]
    assert (task["title"], task["category"]) == (PLAN["title"], "bill")
    assert task["due_date"] == str(today() + timedelta(days=1))
    assert [s["text"] for s in task["steps"]] == ["पिछला bill ढूँढो", "Amount देखो"]
    assert client.get("/tasks").json() == [task]


def test_bad_json_is_retried_once_with_the_error(client, sarvam_api):
    answers = [answer({**PLAN, "steps": []}), answer(PLAN)]
    sarvam_api[CHAT] = lambda _: answers.pop(0)
    assert say(client)["task"]["title"] == PLAN["title"]
    assert "at least 2 items" in sarvam_api.sent[1].content.decode()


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
    sarvam_api[CHAT] = answer({**PLAN, "intent": "other", "title": ""})
    assert say(client, "kaise ho")["task"] is None
    assert client.get("/tasks").json() == []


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
