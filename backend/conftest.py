import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import accounts
import db
import sarvam
from main import app


@pytest.fixture
def sarvam_api(monkeypatch, tmp_path):
    """A fake Sarvam. Map a path to a response body or a function, then read .sent."""

    class Fake(dict):
        sent: list[httpx.Request]

    fake = Fake()
    fake.sent = []

    def handle(request: httpx.Request) -> httpx.Response:
        request.read()
        fake.sent.append(request)
        answer = fake[request.url.path]
        answer = answer(request) if callable(answer) else answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(db, "engine", create_engine(f"sqlite:///{tmp_path / 'test.db'}"))
    monkeypatch.setattr(
        sarvam,
        "http",
        httpx.AsyncClient(
            base_url="https://api.sarvam.ai", transport=httpx.MockTransport(handle)
        ),
    )
    return fake


def log_in(email: str, language: str | None = "hi-IN") -> dict[str, str]:
    """Makes a user. Returns the header that a page sends once they have logged in."""
    with Session(db.engine) as session:
        login = accounts.new_login(session, db.User(email=email, language=language))
    return {"Authorization": f"Bearer {login.token}"}


@pytest.fixture
def client(sarvam_api):
    with TestClient(app) as test_client:
        test_client.headers.update(log_in("meera@example.com"))
        yield test_client
