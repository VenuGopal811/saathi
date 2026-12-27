import json

from test_agent import CHAT, PLAN, answer, say


def fake_chat(plan, *replies):
    """The planner's plan, and then what Saathi says about the chores that are left."""
    replies = list(replies)

    def chat(request):
        is_plan = json.loads(request.content)["model"] == "sarvam-105b"
        return answer(plan if is_plan else {"reply": replies.pop(0)})

    return chat


def test_summary_tells_what_is_left(client, sarvam_api):
    sarvam_api["/translate"] = {"translated_text": "कुछ बाकी नहीं है।"}
    assert client.get("/today").json()["reply"] == "कुछ बाकी नहीं है।"

    sarvam_api[CHAT] = answer({**PLAN, "title": "पासपोर्ट बनवाना", "day_said": None, "due": None})
    say(client, "passport banwana hai")
    sarvam_api[CHAT] = answer({**PLAN, "title": "फीस भरना"})
    done = say(client)["task"]
    client.patch(f"/tasks/{done['id']}", json={"status": "done"})
    sarvam_api[CHAT] = answer(PLAN)
    say(client)

    sarvam_api[CHAT] = fake_chat(PLAN, "Two chores are left.", "दो काम बाकी हैं।")
    result = client.get("/today").json()
    assert (result["reply"], result["task"]) == ("दो काम बाकी हैं।", None)
    facts = json.loads(sarvam_api.sent[-1].content)["messages"][1]["content"]
    assert "Chores left: 2" in facts
    # The day is worked out in code, and the most urgent one comes first.
    assert f"{PLAN['title']} (due tomorrow)\nपासपोर्ट बनवाना\n" in facts
    assert f"Small step to do now: {PLAN['first_step']}" in facts


def test_asking_what_is_left_makes_no_task(client, sarvam_api):
    sarvam_api[CHAT] = answer(PLAN)
    task = say(client)["task"]
    question = {"intent": "list_today", "title": None, "lookup": None, "noted": None}
    sarvam_api[CHAT] = fake_chat({**PLAN, **question}, "एक काम बाकी है।")
    result = say(client, "aaj kya karna hai?")
    assert (result["reply"], result["task"]) == ("एक काम बाकी है।", None)
    assert client.get("/tasks").json() == [task]
