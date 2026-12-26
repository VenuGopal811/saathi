import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import db
import sarvam
from sarvam import SarvamError


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.create_tables()
    yield


app = FastAPI(title="Saathi", lifespan=lifespan)


@app.exception_handler(SarvamError)
async def sarvam_failed(request: Request, error: SarvamError):
    logging.getLogger("uvicorn.error").warning("%s cause=%r", error, error.__cause__)
    return JSONResponse({"detail": str(error)}, status_code=502)


class Transcript(BaseModel):
    transcript: str
    language_code: str | None


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    language_code: str | None = None


MAX_AUDIO_BYTES = 10 * 1024 * 1024  # far above 30 s of browser audio


@app.post("/voice")
async def voice(audio: UploadFile) -> Transcript:
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(400, "The recording is empty.")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too long.")
    # Browsers send "audio/webm;codecs=opus". Sarvam wants the plain type.
    content_type = (audio.content_type or "audio/webm").split(";")[0]
    filename = f"voice.{content_type.split('/')[-1]}"
    result = await sarvam.speech_to_text(data, filename, content_type)
    return Transcript(**result)


@app.post("/speak")
async def speak(body: SpeakRequest) -> Response:
    audio = await sarvam.text_to_speech(body.text, body.language_code)
    return Response(audio, media_type="audio/wav")
