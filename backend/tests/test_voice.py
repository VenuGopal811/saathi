from sqlmodel import Session, select

import db


def test_voice_returns_transcript_logs_the_call_and_caches(client, sarvam_api):
    heard = {"transcript": "कल बिजली का bill भरना है", "language_code": "hi-IN"}
    sarvam_api["/speech-to-text"] = {"request_id": "r1", **heard}
    recording = {"audio": ("voice", b"fake audio", "audio/webm;codecs=opus")}

    response = client.post("/voice", files=recording)
    again = client.post("/voice", files=recording)

    assert response.status_code == 200
    assert response.json() == again.json() == heard
    [request] = sarvam_api.sent  # the second call came from the cache
    body = request.content
    assert request.headers["api-subscription-key"] == "test-key"
    assert b"saaras:v4" in body and b"fake audio" in body and b"codecs" not in body
    assert b'filename="voice.webm"' in body
    with Session(db.engine) as session:
        [row] = session.exec(select(db.CallLog)).all()
    assert (row.product, row.ok) == ("saaras:v4", True)
