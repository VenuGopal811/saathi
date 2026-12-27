"""The agent: understand, plan, act, reply. One Sarvam 105B call covers understand and plan."""

import asyncio
import calendar
import logging
import re
import unicodedata
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    ValidationError,
    WithJsonSchema,
    model_validator,
)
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
Write title, first_step, opening, steps, noted and answer in {language}, in its own script, in simple everyday words, whatever language the user speaks.
title: the chore in a few words. Add no detail they did not give. null only if there is nothing they want done, like a greeting or a question about you.
intent: draft_message if they want words written for a person, a company or an office, like a wish, a message, a complaint or a letter. add_task for anything else they want done, like paying, booking, calling someone or getting a paper made. other only if title is null.
day_said: their own words for the day it is due, copied exactly. null if they named no day. How long something lasts, like 2 days of leave, or a day in the past is not when it is due.
due: that day, as one of: today, tomorrow, day after tomorrow, an English weekday name, "in N days", "5th", "5 January", end of month. Translate the day to English. null if day_said is null. Never work out a date yourself. In Hindi, kal is tomorrow and parso is day after tomorrow.
first_step: one tiny thing to do at home first, in under 2 minutes, like finding an old bill for its number or taking out the old passport.
opening: the step after that, which is opening the right website or app, or getting to the right place. It must not come again in steps.
steps: 1 to 3 more tiny steps after opening, in order, like typing in the number from the bill, and then paying.
draft: only for draft_message, otherwise null. kind is casual for family and friends, formal for offices, societies and officials. text_en is the whole message in simple English, as the user would say it, as a list of its lines: 1 to 3 sentences in one line if casual, a complete short letter if formal, with lines for the subject, the greeting, each paragraph and the end. Use only what they told you. Where a needed fact is missing, put a placeholder like [your name].
name_said: the company, bank, office or city they named, copied exactly. null if they named none.
lookup: a short English search for the website, office, shop or worker this chore needs, like "renew driving licence", "pay credit card bill", "repair ceiling fan" or "complain about garbage", with name_said in it unless that is null. Never guess a name. Never put in a person's name, an amount, a number or a date. null if nothing has to be looked up, like for a message to family, a boss, a landlord or a housing society.
noted: for add_task and draft_message, one short sentence that you have noted the chore, or that the draft is ready to check. You only take notes. You cannot send, pay, book or do the chore, so never say it is done or will be done. null for other.
answer: for other, a short warm answer to them, and then the question what they have been putting off. null for add_task and draft_message."""


DRAFT_LIMITS = {"casual": 1000, "formal": 2000}  # what Mayura and Sarvam Translate accept
# The model often plans to write what Saathi has just written.
DRAFT_STEPS = {
    "casual": ["Read the message once.", "Send the message."],
    "formal": ["Read the letter once.", "Send the letter."],
}


# Steers the model to labels dates.py knows. Not checked here, so an odd label costs only the date.
DUE = (
    "^(today|tomorrow|day after tomorrow|(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day"
    "|in [0-9]{1,3} (days|weeks)|[0-9]{1,2}(st|nd|rd|th)|end of month"
    f"|[0-9]{{1,2}} ({'|'.join(calendar.month_name[1:])}))$"
)


# English words only, so that no number can end up in it
LOOKUP = "^[A-Za-z][A-Za-z &'.-]{2,79}$"


def is_in(script: str, text: str) -> bool:
    return any(unicodedata.name(c, "").startswith(script) for c in text)


# What the user reads. English often starts in lower case, like the examples in the rules.
type Text = Annotated[str, AfterValidator(lambda text: text[:1].upper() + text[1:])]


def is_said(words: str, text: str) -> bool:
    words, text = (" ".join(part.lower().split()) for part in (words, text))
    return words in text


class PlannedDraft(BaseModel):
    kind: Literal["casual", "formal"]
    # Without the pattern it is often in the user's language, and then it is not translated.
    text_en: list[Annotated[str, WithJsonSchema({"type": "string", "pattern": "^[ !#-~]+$"})]] = (
        Field(min_length=1, max_length=8)
    )

    @property
    def text(self) -> str:
        lines = [re.sub(r"^\d+[.)] ", "", line) for line in self.text_en]  # some come numbered
        return ("\n\n" if self.kind == "formal" else " ").join(lines)


class Plan(BaseModel):
    title: Text | None
    intent: Literal["add_task", "draft_message", "other"]
    day_said: str | None
    due: Annotated[str, WithJsonSchema({"type": "string", "pattern": DUE})] | None
    category: Literal["bill", "message", "document", "errand", "health", "other"]
    first_step: Text
    # Left out, as Saathi opens the website. With no place of its own, it ends up in the steps.
    opening: str
    steps: list[Text] = Field(min_length=1, max_length=3)
    draft: PlannedDraft | None
    name_said: str | None
    lookup: Annotated[str, WithJsonSchema({"type": "string", "pattern": LOOKUP})] | None
    noted: Text | None
    answer: Text | None

    @model_validator(mode="before")
    @classmethod
    def null_is_nothing(cls, data):
        return {key: None if value == "null" else value for key, value in data.items()}

    @model_validator(mode="after")
    def is_complete(self):
        if not self.reply.strip():
            raise ValueError("noted is empty, or for other, answer is empty")
        # Or Saathi says that it noted a chore, while nothing is saved.
        if self.intent == "other" and (self.title or self.lookup or "?" not in self.reply):
            raise ValueError("this is add_task, or answer must ask what they are putting off")
        if self.intent != "other" and not self.title:
            raise ValueError("a chore needs a title")
        if self.intent == "draft_message":
            if not self.draft or not self.draft.text.strip():
                raise ValueError("draft_message needs a draft")
            if len(self.draft.text) > DRAFT_LIMITS[self.draft.kind]:
                raise ValueError("the draft is too long")
        return self

    @property
    def reply(self) -> str:
        return (self.answer if self.intent == "other" else self.noted) or ""

    def is_in(self, script: str) -> bool:
        parts = [self.reply]
        if self.intent != "other":
            parts += [self.title, self.first_step, *self.steps]
        return all(is_in(script, part) for part in parts)

    # The model makes up days and names, so their own words for them must be in what they said.
    def due_phrase(self, text: str) -> str | None:
        # In a letter, "2 days" is how long the leave is or the power is out, and not when it is due.
        is_length = self.intent == "draft_message" and (self.due or "").startswith("in ")
        if not self.day_said or is_length:
            return None
        return self.due if is_said(self.day_said, text) else text

    def need(self, text: str) -> str:
        """What OpenRouter may know about the chore. Nothing about messages to family and friends."""
        if not self.lookup or (self.intent == "draft_message" and self.draft.kind == "casual"):
            return ""
        named = self.name_said and is_said(self.name_said, text)
        return sites.tidy(self.lookup, keep_names=bool(named))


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
    remind = (
        f"(Write title, first_step, opening, steps, noted and answer in {language}."
        " Write text_en and lookup in English.)"
    )
    messages = [
        {"role": "system", "content": SYSTEM.format(language=language)},
        {"role": "user", "content": f"{state['text']}\n\n{remind}"},
    ]
    planned = None
    for _ in range(2):
        try:
            answer = await sarvam.chat(messages, Plan.model_json_schema(), 1000)
        except sarvam.SarvamError as e:
            log.warning("planning failed: %s", e)
            continue
        try:
            planned = Plan.model_validate_json(answer)
            if planned.is_in(script):
                break
            problem = f"title, first_step, steps, noted and answer must be in {language}"
        except ValidationError as e:
            problem = e
        log.warning("bad plan: %s", problem)
        messages += [
            {"role": "assistant", "content": answer},
            {
                "role": "user",
                "content": f"That JSON was wrong: {problem}\nSend the corrected JSON.",
            },
        ]
    return {"plan": planned}


async def plan(state: State) -> State:
    """Saves the task. A chore the model could not plan is kept as a plain note."""
    planned = state["plan"]
    if planned and planned.intent == "other":
        if state["source"] == "voice":
            return {"task_id": None}
        planned = None  # a photographed bill is always a chore
    need = planned.need(state["text"]) if planned else ""
    steps = [planned.first_step, *planned.steps] if planned else []
    is_draft = planned and planned.intent == "draft_message"
    if is_draft:
        lines = DRAFT_STEPS[planned.draft.kind]
        steps = await asyncio.gather(
            *(sites.in_language(line, state["language"]) for line in lines)
        )
    task = db.Task(
        owner=state["owner"],
        title=planned.title if planned else state["text"],
        title_lang=state["language"],
        due_date=resolve_due(
            planned.due_phrase(state["text"]) if planned else state["text"], today()
        ),
        category=planned.category if planned else "note",
        source=state["source"],
        steps=[
            db.Step(order=i, text=text, action="draft" if is_draft and i == 0 else "none")
            for i, text in enumerate(steps)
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
        text_en=planned.draft.text,
        body=planned.draft.text,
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
