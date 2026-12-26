import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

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


@pytest.fixture
def client(sarvam_api):
    with TestClient(app, headers={"X-Owner": "a" * 36}) as test_client:
        yield test_client
