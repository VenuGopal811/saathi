import json

import httpx
import pytest
from conftest import log_in
from test_agent import CHAT, LETTER, PLAN, answer, say
from test_doc import PHOTO, fake_vision

import agent
import sites

ROUTER = "/api/v1/chat/completions"


def finds(*names: str, company: str = "", nearby: str = "") -> dict:
    found = {"sites": names, "company": company, "nearby": nearby}
    return {"choices": [{"message": {"content": json.dumps(found)}}]}


@pytest.fixture
def add(client, sarvam_api):
    """Adds a task that needs something looked up."""
    sarvam_api["/translate"] = lambda request: {
        "translated_text": f"हिंदी: {json.loads(request.content)['input']}"
    }

    def add(text: str, **plan) -> dict:
        sarvam_api[CHAT] = answer({**PLAN, "lookup": text, "name_said": text, **plan})
        return say(client, text)["task"]

    return add


def look_up(client, task) -> dict:
    response = client.post(f"/tasks/{task['id']}/sites")
    assert response.status_code == 200, response.text
    return response.json()["lookup"]


def asked(sarvam_api) -> list[str]:
    """What OpenRouter was told, once for each call."""
    calls = [request for request in sarvam_api.sent if request.url.path == ROUTER]
    return [json.loads(call.content)["messages"][1]["content"] for call in calls]


def test_the_list_of_sites_is_sound():
    for site in sites.SITES.values():
        assert site["address"].startswith("https://"), site
        # A site is picked by what it is for, a company by what people call it.
        assert (site["what"] and not site["said"]) or (site["kind"] in sites.KINDS and site["said"])
    assert all(instead in ("", *sites.GENERAL) for _, _, instead in sites.KINDS.values())


def test_the_list_of_pages_is_sound():
    for page in sites.PAGES.values():
        assert (
            page["name"] in sites.SITES and page["address"].startswith("https://") and page["see"]
        )


def test_a_common_chore_opens_its_very_page(client, sarvam_api, add):
    """And Saathi knows what is on it."""
    sarvam_api[ROUTER] = finds(company="electricity")
    home, pay = sites.SITES["UPPCL (Uttar Pradesh)"]["address"], "wss/pay_bill_home"
    assert look_up(client, add("complain about uppcl meter"))["sites"][0]["address"] == home
    task = add("pay uppcl electricity bill")
    assert look_up(client, task)["sites"][0]["address"].endswith(pay)

    told = []

    def lead(request):
        told.append(json.loads(request.content)["messages"][0]["content"])
        return answer({"now": 1, "later": False, "wrong_site": False, "reply": "ठीक है।"})

    sarvam_api[CHAT] = lead
    form = {"event": "start", "is_open": "true"}
    assert client.post(f"/tasks/{task['id']}/talk", data=form).status_code == 200
    assert "Select District" in told[0]


def test_a_phone_recharge_has_steps_of_its_own(client, sarvam_api, add):
    for need, text in [("recharge phone", "மொபைல்"), (None, "मुझे अपना फ़ोन रिचार्ज करना है")]:
        task = add(text, lookup=need, name_said=None)
        assert task["lookup"]["need"] == "recharge phone"
        assert task["steps"][0]["text"] == f"हिंदी: {agent.RECHARGE_STEPS[0]}"
    for need, text in [
        ("recharge dish tv", "dish tv"),
        ("complain about phone recharge", "phone"),
        ("recharge metro card", "metro card"),
        ("", "फ़ोन ठीक कराना है"),
    ]:
        assert not agent.is_phone_recharge(need, text)


def test_a_company_said_by_its_very_name_needs_no_model():
    names = [name for name, site in sites.SITES.items() if site["kind"] == "electricity"]
    assert (
        sites.named("UPPCL.", names) == sites.named("यूपीपीसीएल", names) == "UPPCL (Uttar Pradesh)"
    )
    assert sites.named("upcl", names) == "UPCL (Uttarakhand)"
    assert sites.named("not uppcl", names) is None


def test_a_chore_gets_its_website(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds("Passport Seva", "Made Up Site", nearby="photo studio")
    lookup = look_up(client, add("renew passport"))
    assert lookup["question"] is None
    passport, maps = lookup["sites"]
    assert passport["address"] == sites.SITES["Passport Seva"]["address"]
    assert passport["what"].startswith("हिंदी: ")
    assert maps["address"].endswith("query=photo+studio+near+me")


def test_openrouter_is_asked_once_and_told_no_numbers(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds("Passport Seva")
    lookup = look_up(client, add("Renew passport Z1234567 of 9876543210"))
    assert look_up(client, client.get("/tasks").json()[0]) == lookup
    assert look_up(client, add("renew passport of")) == {**lookup, "task_id": 2}
    assert asked(sarvam_api) == ["renew passport of"]


def test_a_named_company_needs_no_question(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds(company="bank")
    names = {
        "open account in state bank of india": "State Bank of India (SBI)",
        "bank of india kyc": "Bank of India",
        "pay sbi card bill": "SBI Card",
    }
    for need, name in names.items():
        lookup = look_up(client, add(need))
        assert (lookup["question"], lookup["sites"][0]["name"]) == (None, name)


def test_an_unnamed_company_is_asked_for(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds("Bharat Connect", company="electricity")
    lookup = look_up(client, add("pay electricity bill"))
    assert lookup["question"] == f"हिंदी: {sites.KINDS['electricity'][1]}"
    assert "BESCOM (Bengaluru)" in [site["name"] for site in lookup["sites"]]


def test_a_company_the_model_made_up_is_left_out(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds(company="electricity")
    for made_up in None, "TNEB":
        task = add("current bill", lookup="pay tneb electricity bill", name_said=made_up)
        assert look_up(client, task)["question"]
    assert asked(sarvam_api) == ["pay electricity bill"]


def test_a_photographed_bill_names_the_company(client, sarvam_api, add):
    sarvam_api[ROUTER] = finds(company="electricity")
    task = add("pay electricity bill")
    assert look_up(client, task)["question"]
    fake_vision(sarvam_api, biller="BESCOM")
    task = client.post("/doc", files=PHOTO, data={"task_id": task["id"]}).json()["task"]
    lookup = look_up(client, task)
    assert (lookup["question"], lookup["sites"][0]["name"]) == (None, "BESCOM (Bengaluru)")


def test_only_letters_to_companies_and_the_government_are_looked_up(client, sarvam_api, add):
    sarvam_api["/translate"] = {"translated_text": "जन्मदिन मुबारक!"}

    def write(kind, text, lookup):
        draft = {**LETTER, "kind": kind, "text_en": [text]}
        return add(lookup, intent="draft_message", draft=draft)

    wish = write("casual", "Happy birthday!", "birthday wish for Ravi")
    assert wish["lookup"] is None
    assert client.post(f"/tasks/{wish['id']}/sites").status_code == 404
    letter = write("formal", "Dear Society Members,", "complain about water supply")
    assert letter["lookup"] is None
    assert write("formal", "Dear Sir,", "complain about power cut")["lookup"]["need"]


def test_words_are_enough_when_no_free_model_answers(client, sarvam_api, add):
    sarvam_api[ROUTER] = httpx.Response(429)
    assert look_up(client, add("renew passport"))["sites"][0]["name"] == "Passport Seva"
    assert look_up(client, add("pay electricity bill"))["question"]
    # Asked again the next time, as a guess is not kept.
    sarvam_api[ROUTER] = finds("DigiLocker")
    assert look_up(client, add("renew passport"))["sites"][0]["name"] == "DigiLocker"


def test_a_failed_search_can_be_tried_again(client, sarvam_api, add):
    task = add("visit the tailor")
    for bad in httpx.Response(429), {"error": "busy"}, answer({"sites": "Passport Seva"}):
        sarvam_api[ROUTER] = bad
        assert client.post(f"/tasks/{task['id']}/sites").status_code == 502
    answers = [httpx.Response(429), finds("Passport Seva")]
    sarvam_api[ROUTER] = lambda _: answers.pop(0)
    assert look_up(client, task)["sites"][0]["name"] == "Passport Seva"


def test_another_users_task_is_not_looked_up(client, sarvam_api, add):
    task = add("renew passport")
    ravi = log_in("ravi@example.com")
    assert client.post(f"/tasks/{task['id']}/sites", headers=ravi).status_code == 404
    assert client.post(f"/tasks/{task['id']}/talk", headers=ravi).status_code == 404
