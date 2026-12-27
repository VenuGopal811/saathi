"""The agent: understand, plan, act, reply. One Sarvam 105B call covers understand and plan."""

import asyncio
import calendar
import logging
import unicodedata
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError, WithJsonSchema, model_validator
from sqlmodel import Session

import db
import sarvam
import sites
from dates import resolve_due, today

log = logging.getLogger("uvicorn.error")

# The name of each language, and of its script in Unicode
LANGUAGES = {
    "hi-IN": ("Hindi", "DEVANAGARI"),
    "en-IN": ("English", "LATIN"),
    "bn-IN": ("Bengali", "BENGALI"),
    "gu-IN": ("Gujarati", "GUJARATI"),
    "kn-IN": ("Kannada", "KANNADA"),
    "ml-IN": ("Malayalam", "MALAYALAM"),
    "mr-IN": ("Marathi", "DEVANAGARI"),
    "od-IN": ("Odia", "ORIYA"),
    "pa-IN": ("Punjabi", "GURMUKHI"),
    "ta-IN": ("Tamil", "TAMIL"),
    "te-IN": ("Telugu", "TELUGU"),
}

SYSTEM = """You are Saathi. Turn what the user said into one JSON plan.
Send compact JSON on a single line, with no blanks between the parts.
Write title, steps and reply in {language}, in its own script, in simple everyday words, whatever language the user speaks.
intent: draft_message if they want to write or send something to someone, like a wish, a message, a complaint or a letter. add_task for anything else they want done, even if it is not clear what. other only if there is nothing to get done, like a greeting or a question about you.
title: the chore in a few words. Add no detail they did not give.
due: when it is due, as one of: today, tomorrow, day after tomorrow, an English weekday name, "in N days", "5th", "5 January", end of month. Translate the day to English. null if they did not say. Never work out a date yourself. In Hindi, kal is tomorrow and parso is day after tomorrow.
steps: 2 to 4 tiny steps the user does themselves, in order. The first must be so small it takes under 2 minutes at home, like finding the last bill or reading the draft. Saathi opens the right website for them when they start, so finding or opening one is never a step. The draft is already written, so never ask them to write it.
action: draft for the step where the user checks and sends the draft, otherwise none.
draft: only for draft_message, otherwise null. kind is casual for family and friends, formal for offices, societies and officials. text_en is the whole message in simple English, as the user would say it: 1 to 3 sentences if casual, a complete short letter with a subject line if formal. Use only what they told you. Where a needed fact is missing, put a placeholder like [your name].
lookup: a short English search for the website, office, shop or worker this chore needs, like "renew driving licence", "pay BESCOM electricity bill" or "repair ceiling fan". Keep the names of companies, offices and cities. Never put in a person's name, an amount, a number or a date. null if nothing has to be looked up, like for a message to family.
reply: one short sentence saying you have noted the chore, or that the draft is ready to check. For other, nothing is saved, so never say that you noted it. Answer warmly and ask what they have been putting off. You only take notes. You cannot send, pay, book or do the chore, so never say it is done or will be done."""


DRAFT_LIMITS = {"casual": 1000, "formal": 2000}  # what Mayura and Sarvam Translate accept


# Steers the model to labels dates.py knows. Not checked here, so an odd label costs only the date.
DUE = (
    "^(today|tomorrow|day after tomorrow|(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day"
    "|in [0-9]{1,3} (days|weeks)|[0-9]{1,2}(st|nd|rd|th)|end of month"
    f"|[0-9]{{1,2}} ({'|'.join(calendar.month_name[1:])}))$"
)


def is_in(script: str, text: str) -> bool:
    return any(unicodedata.name(c, "").startswith(script) for c in text)


class PlannedStep(BaseModel):
    text: str
    action: Literal["draft", "none"]


class PlannedDraft(BaseModel):
    kind: Literal["casual", "formal"]
    text_en: str


class Plan(BaseModel):
    intent: Literal["add_task", "draft_message", "other"]
    title: str
    due: Annotated[str, WithJsonSchema({"type": "string", "pattern": DUE})] | None
    category: Literal["bill", "message", "document", "errand", "health", "other"]
    steps: list[PlannedStep] = Field(min_length=2, max_length=4)  # ignored for other
    draft: PlannedDraft | None
    lookup: str | None
    reply: str

    @model_validator(mode="after")
    def is_complete(self):
        if not self.reply.strip():
            raise ValueError("reply is empty")
        # Or Saathi says that it noted a chore, while nothing is saved.
        if self.intent == "other" and (self.lookup or "?" not in self.reply):
            raise ValueError("this is add_task, or the reply must ask what they are putting off")
        if self.intent != "other" and not self.title.strip():
            raise ValueError("a chore needs a title")
        if self.intent == "draft_message":
            if not self.draft or not self.draft.text_en.strip():
                raise ValueError("draft_message needs a draft")
            if len(self.draft.text_en) > DRAFT_LIMITS[self.draft.kind]:
                raise ValueError("the draft is too long")
        return self

    def is_in(self, script: str) -> bool:
        parts = [self.reply]
        if self.intent != "other":
            parts += [self.title, *(step.text for step in self.steps)]
        return all(is_in(script, part) for part in parts)

    def need(self) -> str:
        """What OpenRouter may know about the chore. Nothing about messages to family and friends."""
        if self.intent == "draft_message" and self.draft.kind == "casual":
            return ""
        return sites.tidy(self.lookup or "")


class State(TypedDict, total=False):
    owner: str
    text: str
    language: str
    source: str
    plan: Plan | None
    task_id: int | None
    reply: str


async def understand(state: State) -> State:
    language, script = LANGUAGES[state["language"]]
    # Said again after the chore, or the plan often comes in the language the chore was spoken in.
    remind = f"(Write title, steps and reply in {language}. Write text_en in English.)"
    messages = [
        {"role": "system", "content": SYSTEM.format(language=language)},
        {"role": "user", "content": f"{state['text']}\n\n{remind}"},
    ]
    planned = None
    for _ in range(2):
        try:
            answer = await sarvam.chat(messages, schema=Plan.model_json_schema())
        except sarvam.SarvamError as e:
            log.warning("planning failed: %s", e)
            continue
        try:
            planned = Plan.model_validate_json(answer)
            if planned.is_in(script):
                break
            problem = f"title, steps and reply must be in {language}"
        except ValidationError as e:
            problem = e
        log.warning("bad plan: %s", problem)
        messages += [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": f"That JSON was wrong: {problem}\nSend the corrected JSON."},
        ]
    return {"plan": planned}


async def plan(state: State) -> State:
    """Saves the task. A chore the model could not plan is kept as a plain note."""
    planned = state["plan"]
    if planned and planned.intent == "other":
        if state["source"] == "voice":
            return {"task_id": None}
        planned = None  # a photographed bill is always a chore
    need = planned.need() if planned else ""
    task = db.Task(
        owner=state["owner"],
        title=planned.title if planned else state["text"],
        title_lang=state["language"],
        due_date=resolve_due(planned.due if planned else state["text"], today()),
        category=planned.category if planned else "note",
        source=state["source"],
        steps=[
            db.Step(order=i, text=step.text, action=step.action)
            for i, step in enumerate(planned.steps if planned else [])
        ],
        lookup=db.Lookup(need=need) if need else None,
    )
    with Session(db.engine) as session:
        session.add(task)
        session.commit()
        return {"task_id": task.id}


async def act(state: State) -> State:
    """Writes the draft in the user's language. Nothing is ever sent."""
    planned = state["plan"]
    if not state["task_id"] or not planned or planned.intent != "draft_message":
        return {}
    draft = db.Draft(
        task_id=state["task_id"],
        kind=planned.draft.kind,
        lang=state["language"],
        text_en=planned.draft.text_en,
        body=planned.draft.text_en,
    )
    try:
        draft.body = await write_draft(draft)
    except sarvam.SarvamError as e:
        log.warning("draft left in English: %s", e)
        draft.lang = "en-IN"
    with Session(db.engine) as session:
        session.add(draft)
        session.commit()
    return {}


async def write_draft(draft: db.Draft) -> str:
    """Casual goes through Mayura, formal through Sarvam Translate, which has one script."""
    if draft.lang == "en-IN":
        return draft.text_en
    if draft.kind == "casual" and draft.lang in sarvam.VOICES:
        return await sarvam.mayura(draft.text_en, draft.lang, "en-IN", draft.script)
    body = await sarvam.sarvam_translate(draft.text_en, draft.lang, "en-IN")
    if body.strip() != draft.text_en.strip():
        return body
    # Sarvam Translate sometimes hands a letter back in English. Smaller pieces get through.
    paragraphs = draft.text_en.split("\n\n")
    pieces = [sarvam.sarvam_translate(p, draft.lang, "en-IN") for p in paragraphs if p.strip()]
    body = "\n\n".join(await asyncio.gather(*pieces))
    if body.strip() == draft.text_en.strip():
        raise sarvam.SarvamError("Sarvam Translate returned the letter untranslated.")
    return body


async def reply(state: State) -> State:
    if state["plan"]:
        return {"reply": state["plan"].reply}
    return {"reply": await say("I saved it as a note.", state["language"])}


async def say(english: str, language: str) -> str:
    """A fixed English sentence in the user's language, or in English if translation fails."""
    if language == "en-IN":
        return english
    try:
        return await sarvam.sarvam_translate(english, language, "en-IN")
    except sarvam.SarvamError as e:
        log.warning("reply not translated: %s", e)
        return english


graph = StateGraph(State)
graph.add_sequence([understand, plan, act, reply])
graph.add_edge(START, "understand")
graph.add_edge("reply", END)
agent = graph.compile()
