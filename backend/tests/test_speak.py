import asyncio

import httpx
import pytest
from sqlmodel import Session, select

import db
import main


def last_call() -> db.CallLog:
    with Session(db.engine) as session:
        return session.exec(select(db.CallLog).order_by(db.CallLog.id.desc())).first()


def test_speak_passes_sound_on_while_sarvam_is_still_making_it(client, sarvam_api):
    made = []

    async def mp3():
        for piece in (b"one", b"two", b"three"):
            made.append(piece)
            yield piece

    sarvam_api["/text-to-speech/stream"] = lambda request: httpx.Response(200, content=mp3())

    async def listen():
        response = await main.speak(main.SpeakRequest(text="ठीक है", language_code="ta-IN"))
        pieces = response.body_iterator
        assert await anext(pieces) == b"one"
        assert made == [b"one"]
        assert [piece async for piece in pieces] == [b"two", b"three"]
        return response.media_type

    assert asyncio.run(listen()) == "audio/mpeg"
    [request] = sarvam_api.sent
    assert b"nila_ta_customer" in request.content
    assert (last_call().product, last_call().ok) == ("bulbul:v4-flash", True)


@pytest.mark.parametrize(
    "answer, problem",
    [
        (httpx.Response(429, json={"error": "Rate limit"}), "Saathi is busy"),
        (httpx.Response(200, content=b""), "no sound"),
    ],
)
def test_speak_answers_with_an_error_when_there_is_no_sound(client, sarvam_api, answer, problem):
    sarvam_api["/text-to-speech/stream"] = answer
    response = client.post("/speak", json={"text": "ठीक है"})
    assert response.status_code == 502
    assert problem in response.json()["detail"]


def test_speak_logs_a_break_as_failed_and_an_early_goodbye_as_fine(client, sarvam_api):
    async def breaks():
        yield b"one"
        raise httpx.ReadError("cut off")

    async def hear(whole: bool):
        sarvam_api["/text-to-speech/stream"] = lambda request: httpx.Response(
            200, content=breaks()
        )
        sound = main.sarvam.text_to_speech("ठीक है")
        await anext(sound)
        await (anext(sound) if whole else sound.aclose())

    asyncio.run(hear(whole=False))
    assert last_call().ok
    with pytest.raises(main.SarvamError):
        asyncio.run(hear(whole=True))
    assert not last_call().ok
