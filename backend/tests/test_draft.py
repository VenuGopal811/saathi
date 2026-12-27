import json

import httpx
from test_agent import CHAT, LETTER, PLAN, answer, say


def plan_with(kind):
    return {
        **PLAN,
        "intent": "draft_message",
        "draft": {**LETTER, "kind": kind, "text_en": ["Happy birthday!"]},
    }


def fake_translate(request):
    body = json.loads(request.content)
    return {"translated_text": f"{body['model']} {body.get('output_script')}"}


def test_casual_draft_uses_mayura_and_can_change_script(client, sarvam_api):
    sarvam_api[CHAT] = answer(plan_with("casual"))
    sarvam_api["/translate"] = fake_translate
    task = say(client, "chacha ko birthday wish bhejna hai")["task"]
    assert task["draft"]["body"] == "mayura:v1 fully-native"
    assert [(step["action"], step["text"]) for step in task["steps"]] == [
        ("draft", "sarvam-translate:v1 None"),
        ("none", "sarvam-translate:v1 None"),
    ]

    ask = {"draft_id": task["draft"]["id"], "lang": "hi-IN", "script": "roman"}
    assert client.post("/draft", json=ask).json()["body"] == "mayura:v1 roman"
    assert client.get("/tasks").json()[0]["draft"]["script"] == "roman"
    assert client.post("/draft", json={**ask, "lang": "en-IN"}).json()["body"] == (
        "Happy birthday!"
    )
    assert client.post("/draft", json={**ask, "draft_id": 99}).status_code == 404

    sarvam_api["/translate"] = {"translated_text": f"Janamdin {'bahut ' * 90}mubarak ho!"}
    assert client.post("/draft", json=ask).json()["body"] == "Janamdin bahut mubarak ho!"


def test_a_chat_message_gets_full_stops_and_no_signature(client, sarvam_api):
    lines = ["Happy birthday", "Have a great day!", "Love, [Your name]"]
    plan = {**plan_with("casual"), "draft": {**LETTER, "kind": "casual", "text_en": lines}}
    sarvam_api[CHAT] = answer(plan)
    sarvam_api["/translate"] = lambda request: {
        "translated_text": json.loads(request.content)["input"]
    }
    assert say(client)["task"]["draft"]["body"] == "Happy birthday. Have a great day!"


def test_what_they_call_the_person_is_never_translated(client, sarvam_api):
    dadi = {"kind": "casual", "to": "दादी", "to_en": "dadi"}
    texts = [
        "Tell Dadi happy birthday.",
        "Hi Dadi ji, happy birthday to my dear Dadi! Love you, Dadi.",
    ]
    answers = [
        answer({**plan_with("casual"), "draft": {**dadi, "text_en": text}}) for text in texts
    ]
    sarvam_api[CHAT] = lambda _: answers.pop(0)
    sarvam_api["/translate"] = lambda request: {
        "translated_text": f"<{json.loads(request.content)['input']}>"
    }
    draft = say(client)["task"]["draft"]
    assert draft["body"] == "दादी, <happy birthday! Love you.>"
    for lang, script, body in (
        ("hi-IN", "roman", "Dadi, <happy birthday! Love you.>"),
        ("en-IN", "native", "Dadi, happy birthday! Love you."),
    ):
        ask = {"draft_id": draft["id"], "lang": lang, "script": script}
        assert client.post("/draft", json=ask).json()["body"] == body


def test_formal_draft_uses_sarvam_translate(client, sarvam_api):
    sarvam_api[CHAT] = answer(plan_with("formal"))
    sarvam_api["/translate"] = fake_translate
    assert say(client)["task"]["draft"]["body"].startswith("sarvam-translate:v1")


def test_letter_that_comes_back_in_english_is_translated_in_pieces(client, sarvam_api):
    letter = ["Subject: Water", "Please fix it."]
    plan = {**plan_with("formal"), "draft": {**LETTER, "text_en": letter}}
    sarvam_api[CHAT] = answer(plan)

    def stubborn(request):
        text = json.loads(request.content)["input"]
        return {"translated_text": text if "\n\n" in text else "अनुवाद"}

    sarvam_api["/translate"] = stubborn
    assert say(client)["task"]["draft"]["body"] == "अनुवाद\n\nअनुवाद"


def test_draft_stays_in_english_when_translation_fails(client, sarvam_api):
    sarvam_api[CHAT] = answer(plan_with("casual"))
    sarvam_api["/translate"] = lambda _: httpx.Response(500)
    draft = say(client)["task"]["draft"]
    assert (draft["lang"], draft["body"]) == ("en-IN", "Happy birthday!")
