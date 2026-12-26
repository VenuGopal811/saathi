import logging
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

import db
import sarvam
from agent import agent, say, write_draft
from bill import read_bill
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
    text: str = Field(min_length=1, max_length=3500)
    language_code: str | None = None


MAX_AUDIO_BYTES = 10 * 1024 * 1024  # far above 30 s of browser audio
MAX_PHOTO_BYTES = 20 * 1024 * 1024


async def read_upload(upload: UploadFile, limit: int, name: str) -> bytes:
    data = await upload.read(limit + 1)
    if not data:
        raise HTTPException(400, f"The {name} is empty.")
    if len(data) > limit:
        raise HTTPException(413, f"The {name} is too big.")
    return data


@app.post("/voice")
async def voice(audio: UploadFile) -> Transcript:
    data = await read_upload(audio, MAX_AUDIO_BYTES, "recording")
    # Browsers send "audio/webm;codecs=opus". Sarvam wants the plain type.
    content_type = (audio.content_type or "audio/webm").split(";")[0]
    filename = f"voice.{content_type.split('/')[-1]}"
    result = await sarvam.speech_to_text(data, filename, content_type)
    return Transcript(**result)


@app.post("/speak")
async def speak(body: SpeakRequest) -> StreamingResponse:
    sound = sarvam.text_to_speech(body.text, body.language_code)
    # Wait for the first piece, so a failed call can still answer with an error.
    first = await anext(sound, None)
    if not first:
        raise SarvamError("Sarvam sent no sound for this text.")

    async def pieces():
        yield first
        async for piece in sound:
            yield piece

    return StreamingResponse(pieces(), media_type="audio/mpeg")


class AgentRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language_code: str | None = None


class AgentReply(BaseModel):
    reply: str
    language_code: str
    task: db.TaskOut | None


class DraftRequest(BaseModel):
    draft_id: int
    lang: str = Field(pattern="^[a-z]{2,3}-IN$")
    script: Literal["native", "roman"] = "native"


class TaskUpdate(BaseModel):
    status: Literal["pending", "done"]


class StepUpdate(BaseModel):
    done: bool


def load_task(session: Session, task_id: int) -> db.Task:
    task = session.get(db.Task, task_id)
    if not task:
        raise HTTPException(404, "That task no longer exists.")
    return task


def agent_reply(reply: str, language: str, task_id: int | None) -> AgentReply:
    with Session(db.engine) as session:
        task = db.TaskOut.model_validate(load_task(session, task_id)) if task_id else None
        return AgentReply(reply=reply, language_code=language, task=task)


@app.post("/agent")
async def run_agent(body: AgentRequest) -> AgentReply:
    language = body.language_code or "hi-IN"
    state = await agent.ainvoke({"text": body.text, "language": language, "source": "voice"})
    return agent_reply(state["reply"], language, state["task_id"])


@app.post("/doc")
async def doc(
    photo: UploadFile,
    task_id: Annotated[int | None, Form()] = None,
    language_code: Annotated[str, Form()] = "hi-IN",
) -> AgentReply:
    """Fills in a task from a bill photo, or makes a new task when none is given."""
    if photo.content_type not in ("image/jpeg", "image/png"):
        raise HTTPException(415, "Send a JPEG or PNG photo.")
    data = await read_upload(photo, MAX_PHOTO_BYTES, "photo")
    if task_id:
        with Session(db.engine) as session:
            load_task(session, task_id)  # fail before paying to read the photo

    bill, confidence = await read_bill(data, photo.filename or "photo", photo.content_type)
    if not bill.model_dump(exclude_none=True):
        raise HTTPException(422, "No bill details found. Try a closer, brighter photo.")
    if not task_id:
        state = await agent.ainvoke(
            {"text": f"Pay this: {bill.in_words()}", "language": language_code, "source": "doc"}
        )
        task_id = state["task_id"]
    with Session(db.engine) as session:
        task = load_task(session, task_id)
        task.due_date = bill.due_date or task.due_date
        session.merge(db.DocFields(task_id=task_id, confidence=confidence, **bill.model_dump()))
        session.commit()
    reply = await say(f"I read it: {bill.in_words()}. Please check it once.", language_code)
    return agent_reply(reply, language_code, task_id)


@app.post("/draft")
async def redo_draft(body: DraftRequest) -> db.Draft:
    """Writes a saved draft again in another language or script."""
    with Session(db.engine, expire_on_commit=False) as session:
        draft = session.get(db.Draft, body.draft_id)
        if not draft:
            raise HTTPException(404, "That draft no longer exists.")
        draft.lang, draft.script = body.lang, body.script
        draft.body = await write_draft(draft)
        session.commit()
        return draft


@app.get("/tasks")
def list_tasks() -> list[db.TaskOut]:
    with Session(db.engine) as session:
        tasks = session.exec(
            select(db.Task).order_by(
                col(db.Task.status).desc(),  # pending before done
                col(db.Task.due_date).asc().nulls_last(),
                col(db.Task.id).desc(),
            )
        )
        return [db.TaskOut.model_validate(task) for task in tasks]


@app.patch("/tasks/{task_id}")
def update_task(task_id: int, body: TaskUpdate) -> db.TaskOut:
    with Session(db.engine) as session:
        task = load_task(session, task_id)
        task.status = body.status
        session.commit()
        return db.TaskOut.model_validate(task)


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int) -> None:
    with Session(db.engine) as session:
        session.delete(load_task(session, task_id))
        session.commit()


@app.patch("/steps/{step_id}")
def update_step(step_id: int, body: StepUpdate) -> db.TaskOut:
    with Session(db.engine) as session:
        step = session.get(db.Step, step_id)
        if not step:
            raise HTTPException(404, "That step no longer exists.")
        step.done = body.done
        session.commit()
        return db.TaskOut.model_validate(load_task(session, step.task_id))
