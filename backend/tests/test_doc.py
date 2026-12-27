import json

from test_agent import CHAT, PLAN, answer, say

JOB = "/doc-ai/v1/job"
PHOTO = {"photo": ("bill.jpg", b"fake photo", "image/jpeg")}


def fake_vision(api, **fields):
    api[f"{JOB}/extract"] = {"job_id": "j1", "status": "pending"}
    api[f"{JOB}/j1/status"] = {"status": "completed"}
    api[f"{JOB}/j1/results"] = {
        "result": {"biller": None, "amount": None, "due_date": None, "account_no": None, **fields},
        "annotations": {name: {"confidence": 0.9, "sources": []} for name in fields},
    }
    api["/translate"] = {"translated_text": "पढ़ लिया"}


def test_photo_fills_in_an_existing_task(client, sarvam_api):
    sarvam_api[CHAT] = answer(PLAN)
    task = say(client)["task"]
    fake_vision(sarvam_api, biller="BESCOM", amount="1,240", due_date="2027-01-05")

    result = client.post("/doc", files=PHOTO, data={"task_id": task["id"]}).json()

    assert result["reply"] == "पढ़ लिया"
    assert result["task"]["id"] == task["id"]
    assert result["task"]["due_date"] == "2027-01-05"
    doc = result["task"]["doc"]
    assert (doc["biller"], doc["amount"], doc["account_no"]) == ("BESCOM", 1240, None)
    assert doc["confidence"]["amount"] == 0.9
    # A second photo replaces the first one's fields.
    fake_vision(sarvam_api, amount=900)
    other = {"photo": ("b.jpg", b"another photo", "image/jpeg")}
    again = client.post("/doc", files=other, data={"task_id": task["id"]}).json()["task"]
    assert (again["doc"]["amount"], again["doc"]["biller"]) == (900, None)
    assert again["due_date"] == "2027-01-05"
    assert client.delete(f"/tasks/{task['id']}").status_code == 204


def test_photo_alone_makes_a_task(client, sarvam_api):
    fake_vision(sarvam_api, biller="BESCOM", amount=1240, due_date="2027-01-05")
    sarvam_api[CHAT] = answer({**PLAN, "due": None})
    task = client.post("/doc", files=PHOTO).json()["task"]
    assert (task["source"], task["due_date"]) == ("doc", "2027-01-05")
    assert task["steps"][0]["text"] == "पढ़ लिया"  # not to find the bill, which is in the photo
    assert task["doc"]["amount"] == 1240
    # The planner got the bill in the user's language, or it would answer in English.
    chat = next(request for request in sarvam_api.sent if request.url.path == CHAT)
    assert json.loads(chat.content)["messages"][1]["content"].startswith("पढ़ लिया\n")


def test_photo_without_a_bill_changes_nothing(client, sarvam_api):
    fake_vision(sarvam_api)
    assert client.post("/doc", files=PHOTO).status_code == 422
    assert client.post("/doc", files=PHOTO, data={"task_id": 99}).status_code == 404
    pdf = {"photo": ("b.pdf", b"x", "application/pdf")}
    assert client.post("/doc", files=pdf).status_code == 415
    assert client.get("/tasks").json() == []
