import httpx
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

import db
import sarvam
from main import app


def test_voice_returns_transcript_and_logs_the_call(monkeypatch, tmp_path):
    sent = []

    def fake_saaras(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(
            200,
            json={
                "request_id": "r1",
                "transcript": "कल बिजली का बिल भरना है",
                "language_code": "hi-IN",
            },
        )

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(db, "engine", create_engine(f"sqlite:///{tmp_path / 'test.db'}"))
    monkeypatch.setattr(
        sarvam,
        "http",
        httpx.AsyncClient(
            base_url="https://api.sarvam.ai", transport=httpx.MockTransport(fake_saaras)
        ),
    )

    with TestClient(app) as client:
        response = client.post(
            "/voice", files={"audio": ("voice", b"fake audio", "audio/webm;codecs=opus")}
        )

    assert response.status_code == 200
    assert response.json() == {
        "transcript": "कल बिजली का बिल भरना है",
        "language_code": "hi-IN",
    }
    [request] = sent
    body = request.read()
    assert request.url.path == "/speech-to-text"
    assert request.headers["api-subscription-key"] == "test-key"
    assert b"saaras:v4" in body and b"fake audio" in body and b"codecs" not in body
    assert b'filename="voice.webm"' in body
    with Session(db.engine) as session:
        [row] = session.exec(select(db.CallLog)).all()
    assert (row.product, row.ok) == ("saaras:v4", True)
