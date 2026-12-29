import json

import pytest
from fastapi.routing import APIRoute
from sqlmodel import Session, SQLModel, select
from test_agent import CHAT, PLAN, answer, say

import accounts
import db
from main import app

ASHA = {"email": "Asha@Example.com", "password": "ek do teen"}
OPEN = {"/usage", "/account/signup", "/account/login", "/account/logout", "/account/google"}
OPEN |= {"/account/guest"}
OPEN |= {"/calendar/{key}.ics"}  # the key cannot be guessed, and only the owner is given it


def bearer(response) -> dict[str, str]:
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def visitor(client):
    del client.headers["Authorization"]
    return client


@pytest.fixture
def google(monkeypatch):
    """What Google would say about the person. Change it, or put an error in "error"."""
    person = {"sub": "g1", "email": "ravi@gmail.com", "email_verified": True}

    def check(token, request, audience, **_):
        assert (token, audience) == ("from-google", "our-id")
        if error := person.get("error"):
            raise error
        return person

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "our-id")
    monkeypatch.setattr(accounts.id_token, "verify_oauth2_token", check)
    return person


def test_every_route_needs_a_login_but_the_way_in(visitor):
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    routes += [route for route in accounts.router.routes if isinstance(route, APIRoute)]
    closed = {(m, r.path) for r in routes if r.path not in OPEN for m in r.methods}
    assert len(closed) >= 11
    for method, path in closed:
        url = path.replace("{task_id}", "1").replace("{step_id}", "1")
        assert visitor.request(method, url).status_code == 401, (method, path)


def test_sign_up_log_out_and_back_in(visitor, sarvam_api):
    asha = bearer(visitor.post("/account/signup", json=ASHA))
    assert visitor.get("/account", headers=asha).json() == {
        "email": "asha@example.com",
        "guest": False,
        "language": None,
    }
    visitor.headers.update(asha)
    sarvam_api[CHAT] = answer(PLAN)
    task = say(visitor)["task"]

    assert visitor.post("/account/logout").status_code == 204
    assert visitor.get("/tasks").status_code == 401

    visitor.headers.update(bearer(visitor.post("/account/login", json=ASHA)))
    assert visitor.get("/tasks").json() == [task]


def test_bad_sign_ups(visitor):
    bearer(visitor.post("/account/signup", json=ASHA))
    again = visitor.post("/account/signup", json={**ASHA, "email": " asha@example.com"})
    assert (again.status_code, "Sign in" in again.json()["detail"]) == (409, True)
    for wrong in ({"email": "asha"}, {"password": "short"}, {"password": "x" * 129}):
        assert visitor.post("/account/signup", json={**ASHA, **wrong}).status_code == 422


def test_guessing_a_password_locks_the_account_for_a_while(visitor, monkeypatch):
    bearer(visitor.post("/account/signup", json=ASHA))
    guess = {**ASHA, "password": "not this one"}
    for _ in range(accounts.WRONG_TRIES):
        assert visitor.post("/account/login", json=guess).status_code == 401
    assert visitor.post("/account/login", json=ASHA).status_code == 429

    later = accounts.time.time() + accounts.LOCK_SECONDS + 1
    monkeypatch.setattr(accounts.time, "time", lambda: later)
    bearer(visitor.post("/account/login", json=ASHA))


def test_a_login_ends_after_a_month(client, monkeypatch):
    later = accounts.time.time() + accounts.LOGIN_SECONDS + 1
    monkeypatch.setattr(accounts.time, "time", lambda: later)
    assert client.get("/tasks").status_code == 401


def test_google_makes_an_account_and_finds_it_again(visitor, google):
    assert visitor.get("/account/google").json() == {"client_id": "our-id"}
    ask = {"credential": "from-google"}
    bearer(visitor.post("/account/google", json=ask))
    google["email"] = "ravi.new@gmail.com"  # people can change it, their id stays
    ravi = bearer(visitor.post("/account/google", json=ask))
    assert visitor.get("/account", headers=ravi).json()["email"] == "ravi@gmail.com"

    google["error"] = ValueError("Token expired")
    assert visitor.post("/account/google", json=ask).status_code == 401


def test_google_takes_over_an_account_only_for_addresses_it_runs(visitor, google):
    someone = {"email": "ravi@gmail.com", "password": "set by who knows"}
    old = bearer(visitor.post("/account/signup", json=someone))
    ravi = bearer(visitor.post("/account/google", json={"credential": "from-google"}))
    assert visitor.get("/account", headers=ravi).json()["email"] == "ravi@gmail.com"
    assert visitor.get("/account", headers=old).status_code == 401
    assert "Google" in visitor.post("/account/login", json=someone).json()["detail"]

    asha = bearer(visitor.post("/account/signup", json=ASHA))
    google.update(sub="g2", email="asha@example.com")
    refused = visitor.post("/account/google", json={"credential": "from-google"})
    assert refused.status_code == 409
    assert visitor.get("/account", headers=asha).status_code == 200


def test_google_is_off_without_a_client_id(visitor, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert visitor.get("/account/google").json() == {"client_id": None}
    assert visitor.post("/account/google", json={"credential": "any"}).status_code == 404


def test_saathi_speaks_the_language_the_user_picked(client, sarvam_api):
    assert client.patch("/account", json={"language": "fr-FR"}).status_code == 422
    assert client.patch("/account", json={"language": "kn-IN"}).json()["language"] == "kn-IN"
    sarvam_api[CHAT] = answer(PLAN)
    result = say(client, "kal tak bijli ka bill bharna hai")
    assert (result["language_code"], result["task"]["title_lang"]) == ("kn-IN", "kn-IN")
    [system, user] = json.loads(sarvam_api.sent[0].content)["messages"]
    assert "in Kannada" in system["content"] and "in Kannada" in user["content"]


def test_a_guest_leaves_nothing_behind(client, sarvam_api, monkeypatch):
    sarvam_api[CHAT] = answer(PLAN)
    sarvam_api["/speech-to-text"] = {"transcript": "bijli ka bill", "language_code": "hi-IN"}
    meera = client.headers["Authorization"]
    task = say(client)["task"]

    def visit():
        client.headers.update(bearer(client.post("/account/guest")))
        assert client.get("/account").json()["guest"]
        assert client.get("/tasks").json() == []
        client.post("/voice", files={"audio": ("voice.webm", b"sound", "audio/webm")})
        assert len(client.get("/tasks").json()) == 0
        assert client.delete(f"/tasks/{task['id']}").status_code == 404
        say(client)
        assert len(client.get("/tasks").json()) == 1

    def all_that_is_kept():
        with Session(db.engine) as session:
            tables = [t for t in SQLModel.metadata.sorted_tables if t.name != "calllog"]
            return {t.name: len(session.exec(select(t)).all()) for t in tables}

    before = all_that_is_kept()
    visit()
    assert all_that_is_kept() != before
    assert client.post("/account/logout").status_code == 204
    assert all_that_is_kept() == before

    visit()  # and closes the page
    later = accounts.time.time() + accounts.GUEST_SECONDS + 1
    monkeypatch.setattr(accounts.time, "time", lambda: later)
    assert client.get("/tasks").status_code == 401
    accounts.clean_up()
    assert all_that_is_kept() == before
    assert client.get("/tasks", headers={"Authorization": meera}).json() == [task]


def test_tester_accounts_follow_the_password_on_the_server(visitor, monkeypatch):
    tester = {"email": accounts.TESTERS[0], "password": "first password"}
    accounts.set_up_testers()
    assert visitor.post("/account/login", json=tester).status_code == 401

    monkeypatch.setenv("TEST_PASSWORD", tester["password"])
    accounts.set_up_testers()
    login = bearer(visitor.post("/account/login", json=tester))
    accounts.set_up_testers()  # the server starts again
    assert visitor.get("/account", headers=login).status_code == 200

    monkeypatch.setenv("TEST_PASSWORD", "second password")
    accounts.set_up_testers()
    assert visitor.get("/account", headers=login).status_code == 401
    assert visitor.post("/account/login", json=tester).status_code == 401
