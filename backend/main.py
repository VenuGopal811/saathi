import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, Json
from sqlmodel import Session

import accounts
import db
import guide
import sarvam
import sites
from agent import agent, say, whats_left, write_draft
from bill import read_bill
from dates import IST
from reminder import calendar_file
from sarvam import SarvamError


async def keep_awake(address: str):
    """Railway's free plan puts an app to sleep after 5 quiet minutes, and waking it is slow."""
    async with httpx.AsyncClient() as http:
        while True:
            await asyncio.sleep(240)
            accounts.clean_up()
            with suppress(httpx.HTTPError):
                await http.get(f"https://{address}/usage")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.create_tables()
    accounts.clean_up()
    accounts.set_up_testers()
    address = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    awake = address and asyncio.create_task(keep_awake(address))
    yield
    if awake:
        awake.cancel()


app = FastAPI(title="Saathi", lifespan=lifespan)
# Online, the page lives on another address. Any page may call: there are no cookies to abuse, and
# all but /usage and signing in needs the token that a login gives.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(accounts.router)


def owner_of(user: accounts.User) -> str:
    return user.email if user.guest else str(user.id)


def language_of(user: accounts.User) -> str:
    return user.language or "hi-IN"


Owner = Annotated[str, Depends(owner_of)]
Language = Annotated[str, Depends(language_of)]
signed_in = [Depends(accounts.signed_in)]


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
async def voice(user: accounts.User, audio: UploadFile) -> Transcript:
    data = await read_upload(audio, MAX_AUDIO_BYTES, "recording")
    # Browsers send "audio/webm;codecs=opus". Sarvam wants the plain type.
    content_type = (audio.content_type or "audio/webm").split(";")[0]
    filename = f"voice.{content_type.split('/')[-1]}"
    result = await sarvam.speech_to_text(data, filename, content_type, keep=not user.guest)
    return Transcript(**result)


@app.post("/speak", dependencies=signed_in)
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


def load_task(session: Session, owner: str, task_id: int) -> db.Task:
    task = session.get(db.Task, task_id)
    if not task or task.owner != owner:
        raise HTTPException(404, "That task no longer exists.")
    return task


def read_task(owner: str, task_id: int) -> db.TaskOut:
    with Session(db.engine) as session:
        return db.TaskOut.model_validate(load_task(session, owner, task_id))


def agent_reply(owner: str, reply: str, language: str, task_id: int | None) -> AgentReply:
    task = read_task(owner, task_id) if task_id else None
    return AgentReply(reply=reply, language_code=language, task=task)


@app.post("/agent")
async def run_agent(owner: Owner, language: Language, body: AgentRequest) -> AgentReply:
    state = await agent.ainvoke(
        {"owner": owner, "text": body.text, "language": language, "source": "voice"}
    )
    return agent_reply(owner, state["reply"], language, state["task_id"])


@app.post("/doc")
async def doc(
    user: accounts.User,
    owner: Owner,
    language: Language,
    photo: UploadFile,
    task_id: Annotated[int | None, Form()] = None,
) -> AgentReply:
    """Fills in a task from a bill photo, or makes a new task when none is given."""
    if photo.content_type not in ("image/jpeg", "image/png"):
        raise HTTPException(415, "Send a JPEG or PNG photo.")
    data = await read_upload(photo, MAX_PHOTO_BYTES, "photo")
    if known := task_id:
        with Session(db.engine) as session:
            load_task(session, owner, task_id)  # fail before paying to read the photo

    name = photo.filename or "photo"
    bill, confidence = await read_bill(data, name, photo.content_type, keep=not user.guest)
    if not bill.model_dump(exclude_none=True):
        raise HTTPException(422, "No bill details found. Try a closer, brighter photo.")
    if not task_id:
        # The planner writes in the language it reads, so hand it the bill in the user's own.
        text = await say(f"I have to pay my {bill.in_words()}.", language)
        state = await agent.ainvoke(
            {"owner": owner, "text": text, "language": language, "source": "doc"}
        )
        task_id = state["task_id"]
    with Session(db.engine) as session:
        task = load_task(session, owner, task_id)
        task.due_date = bill.due_date or task.due_date
        session.merge(db.DocFields(task_id=task_id, confidence=confidence, **bill.model_dump()))
        if known and bill.biller:  # now it is clear whose website is needed
            session.merge(db.Lookup(task_id=task_id, need=sites.tidy(f"pay {bill.biller} bill")))
        session.commit()
    reply = await say(f"I read your {bill.in_words()}. Please check it once.", language)
    return agent_reply(owner, reply, language, task_id)


@app.post("/draft")
async def redo_draft(owner: Owner, body: DraftRequest) -> db.Draft:
    """Writes a saved draft again in another language or script."""
    with Session(db.engine, expire_on_commit=False) as session:
        draft = session.get(db.Draft, body.draft_id)
        if not draft:
            raise HTTPException(404, "That draft no longer exists.")
        load_task(session, owner, draft.task_id)
        draft.lang, draft.script = body.lang, body.script
        draft.body = await write_draft(draft)
        session.commit()
        return draft


@app.get("/tasks")
def list_tasks(owner: Owner) -> list[db.TaskOut]:
    return db.tasks_of(owner)


@app.get("/today")
async def read_out(owner: Owner, language: Language) -> AgentReply:
    """What is left to do, in about 20 seconds of speech."""
    return agent_reply(owner, await whats_left(owner, language), language, None)


@app.patch("/tasks/{task_id}")
def update_task(owner: Owner, task_id: int, body: TaskUpdate) -> db.TaskOut:
    with Session(db.engine) as session:
        task = load_task(session, owner, task_id)
        task.status = body.status
        session.commit()
        return db.TaskOut.model_validate(task)


def save_sites(
    owner: str, task_id: int, question: str | None, found: list[sites.Site]
) -> db.TaskOut:
    with Session(db.engine) as session:
        task = load_task(session, owner, task_id)
        task.lookup.question, task.lookup.sites = question, found
        session.commit()
        return db.TaskOut.model_validate(task)


@app.post("/tasks/{task_id}/sites")
async def find_sites(owner: Owner, language: Language, task_id: int) -> db.TaskOut:
    """The page asks for these once a task is open, so the spoken reply never waits for them."""
    task = read_task(owner, task_id)
    if not task.lookup:
        raise HTTPException(404, "This task needs no website.")
    if task.lookup.sites is not None:
        return task
    return save_sites(owner, task_id, *await sites.find(task.lookup.need, language))


class TalkReply(BaseModel):
    heard: str
    reply: str
    language_code: str
    over: bool
    lines: list[guide.Line]  # to send with the next turn, as only the page keeps them
    task: db.TaskOut


@app.post("/tasks/{task_id}/talk")
async def talk(
    owner: Owner,
    language: Language,
    task_id: int,
    sound: UploadFile | None = None,
    event: Annotated[Literal["start", "next", "quiet"] | None, Form()] = None,
    choice: Annotated[str | None, Form()] = None,
    is_open: Annotated[bool, Form()] = False,
    lines: Annotated[Json[Annotated[list[guide.Line], Field(max_length=8)]], Form()] = [],
) -> TalkReply:
    """One turn of the live talk while someone does a task: something they said or tapped.

    A choice answers Saathi's question. Any name that is not in the list means theirs is not there.
    is_open tells if the website comes up by itself, or if they have to tap a button for it.
    """
    task = read_task(owner, task_id)
    heard, said = "", guide.EVENTS[event or "start"]
    if event == "start" and task.lookup and task.lookup.sites is None:
        try:
            task = await find_sites(owner, language, task_id)
        except HTTPException:
            said = guide.EVENTS["no site"]
    lookup = task.lookup
    names = [site["name"] for site in lookup.sites] if lookup and lookup.question else []

    def answer(reply: str, over: bool = False) -> TalkReply:
        turn = [guide.Line(role="user", content=said), guide.Line(role="assistant", content=reply)]
        return TalkReply(
            heard=heard,
            reply=reply,
            language_code=language,
            over=over,
            lines=[*lines, *turn][-8:] if reply else lines,
            task=read_task(owner, task_id),
        )

    if sound:
        data = await read_upload(sound, MAX_AUDIO_BYTES, "sound")
        heard = said = guide.blank(await sarvam.hear(data, names)).strip()
        if not heard:
            return answer("")

    if names:
        if heard and not (choice := sites.named(heard, names)):
            turn = await guide.pick(task, language, heard, lines)
            if turn.later or turn.choice == "unclear":
                return answer(turn.reply, turn.later)
            choice = turn.choice
        if choice is None:
            return answer(lookup.question)
        company = choice if choice in names else ""
        found = await sites.settle(lookup.need, language, company)
        task = save_sites(owner, task_id, None, found)
        said = guide.EVENTS["found" if company else "not here"]
    elif event == "next" and not heard:
        task = finish_steps(owner, task_id, at_step(task) + 1)

    # Only their own words can move them on, end the talk, or say that the website is wrong.
    spoken = said == heard
    at = at_step(task)
    turn = await guide.lead(task, language, said, lines, at, spoken, is_open)
    if spoken and turn.wrong_site and lookup:
        question, found = await sites.find(lookup.need, language, again=True)
        if question:
            save_sites(owner, task_id, question, found)
            return answer(question)
    is_done = turn.now > len(task.steps)
    if spoken and turn.later and is_done:  # "the rest tomorrow" does not finish anything
        return answer(turn.reply, over=True)
    if turn.now != at:
        finish_steps(owner, task_id, turn.now)
    return answer(turn.reply, is_done or spoken and turn.later)


def at_step(task: db.TaskOut) -> int:
    """The number of the first step that is not done, or one past the last."""
    return next((n for n, step in enumerate(task.steps, 1) if not step.done), len(task.steps) + 1)


def finish_steps(owner: str, task_id: int, now: int) -> db.TaskOut:
    """Ticks the steps before this one. The task is done once that is all of them."""
    with Session(db.engine) as session:
        task = load_task(session, owner, task_id)
        for number, step in enumerate(task.steps, 1):
            step.done = number < now
        if now > len(task.steps):
            task.status = "done"
        session.commit()
        return db.TaskOut.model_validate(task)


calendar_files: dict[str, str] = {}


@app.post("/tasks/{task_id}/calendar")
async def make_calendar_file(owner: Owner, task_id: int, request: Request) -> str:
    """The address of the task as a calendar file. It works for 10 minutes and without a login,
    as phones offer to add an event only when the file comes from a plain link."""
    page = request.headers.get("origin", "")
    key = secrets.token_urlsafe()
    calendar_files[key] = calendar_file(read_task(owner, task_id), datetime.now(IST), page)
    asyncio.get_running_loop().call_later(600, calendar_files.pop, key)
    return f"/calendar/{key}.ics"


@app.get("/calendar/{key}.ics")
def open_calendar_file(key: str) -> Response:
    if key not in calendar_files:
        raise HTTPException(404, "This link has ended. Go back and tap Add to calendar again.")
    # Shown "inline", an iPhone opens it in the calendar. As an "attachment" it only saves it.
    headers = {"Content-Disposition": 'inline; filename="saathi.ics"'}
    return Response(calendar_files[key], media_type="text/calendar", headers=headers)


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(owner: Owner, task_id: int) -> None:
    with Session(db.engine) as session:
        session.delete(load_task(session, owner, task_id))
        session.commit()


@app.patch("/steps/{step_id}")
def update_step(owner: Owner, step_id: int, body: StepUpdate) -> db.TaskOut:
    with Session(db.engine) as session:
        step = session.get(db.Step, step_id)
        if not step:
            raise HTTPException(404, "That step no longer exists.")
        task = load_task(session, owner, step.task_id)
        step.done = body.done
        session.commit()
        return db.TaskOut.model_validate(task)


@app.get("/usage")
def usage() -> dict[str, float]:
    """Estimated Sarvam credits, to see in time that they are running low."""
    return {
        "last_24_hours": sarvam.credits_used(days=1),
        "daily_limit": sarvam.DAILY_CREDITS,
        "in_total": sarvam.credits_used(),
    }
