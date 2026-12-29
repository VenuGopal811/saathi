"""The agent: understand, plan, act, reply. One Sarvam 105B call covers understand and plan."""

import asyncio
import calendar
import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    ValidationError,
    WithJsonSchema,
    create_model,
    model_validator,
)
from sqlmodel import Session

import db
import sarvam
import sites
from dates import in_words, resolve_due, settle_kal, today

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

# How to say "you" with respect
YOU = {
    "hi-IN": "आप",
    "en-IN": "you",
    "bn-IN": "আপনি",
    "gu-IN": "તમે",
    "kn-IN": "ನೀವು",
    "ml-IN": "നിങ്ങൾ",
    "mr-IN": "तुम्ही",
    "od-IN": "ଆପଣ",
    "pa-IN": "ਤੁਸੀਂ",
    "ta-IN": "நீங்கள்",
    "te-IN": "మీరు",
}

SYSTEM = """You are Saathi. Turn what the user said into one JSON plan.
Send compact JSON on a single line, with no blanks between the parts.
Write title, first_step, opening, steps, noted and answer in {language}, in its own script, in simple everyday words, whatever language the user speaks.
title: the chore in a few words. Add no detail they did not give. null only if there is nothing they want done, like a greeting or a question about you.
intent: draft_message if they want words written for a person, a company or an office, like a wish, a message, a complaint or a letter. add_task for anything else they want done, like paying, booking, calling someone or getting a paper made. complete_task if they tell you that they did a chore, like "I paid the bill" or "I called my mother". Something that ran out, broke, expired or got lost is a chore to do, so add_task. list_today if they ask what they have to do or which chores are left. other only if title is null.
day_said: their own words for the day it is due, copied exactly. null if they named no day. How long something lasts, like 2 days of leave, is not when it is due.
due: that day, as one of: today, tomorrow, day after tomorrow, yesterday, day before yesterday, an English weekday name, "in N days", "5th", "5 January", end of month. Translate the day to English. null if day_said is null. Never work out a date yourself. In Hindi, kal is tomorrow in "kal bharna hai", and yesterday in "kal bharna tha", "kal toot gaya" and "kal se nahin aaya". parso goes the same way. Punjabi, Bengali, Gujarati and Odia also have one word for both.
first_step: one tiny thing to do at home first, in under 2 minutes, like finding an old bill for its number or taking out the old passport.
opening: the step after that, which is opening the right website or app, or getting to the right place. It must not come again in steps.
steps: 1 to 3 more tiny steps after opening, in order, like typing in the number from the bill, and then paying. null only if there is no chore to do.
draft: only for draft_message, otherwise null. kind is casual for family, friends and neighbours, formal for offices, societies and officials. to is what the user calls the person when they talk to them, in {language}, like a name or their word for uncle. to_en is the same word in English letters, like Chacha ji. Both are null if formal. text_en is the whole message in simple English. If casual, it is one text, a chat message of 1 to 3 sentences that speaks straight to them, like "I will be late today." to stands in front of it, so leave their name out of it. If formal, it is a complete short letter, as a list of its lines: the subject, the greeting, each paragraph and the end, with a placeholder like [your name] where a needed fact is missing. Use only what they told you.
name_said: the company, bank, office or city they named, copied exactly. null if they named none.
lookup: a short English search for the website, office, shop or worker this chore needs: a verb such as renew, pay, book, repair or complain about, and then the very thing they spoke of, with name_said in it unless that is null. Never guess a name. Never put in a person's name, an amount, a number or a date. null if nothing has to be looked up.
noted: for add_task and draft_message, one short sentence that you have noted the chore, or that the draft is ready to check. You only take notes. You cannot send, pay, book or do the chore, so never say it is done or will be done. null for the rest.
answer: for other, a short warm answer to them, and then the question what they have been putting off. null for the rest."""


DRAFT_LIMITS = {"casual": 1000, "formal": 2000}  # what Mayura and Sarvam Translate accept
# The model often plans to write what Saathi has just written.
DRAFT_STEPS = {
    "casual": ["Read the message once.", "Send the message."],
    "formal": ["Read the letter once.", "Send the letter."],
}


CHECK_BILL = "Check the amount and the last date on the bill."
# The model's own steps for this often look for an old bill, which nobody has.
RECHARGE_STEPS = [
    "Keep your phone number ready.",
    "Type the phone number on the website.",
    "Choose a recharge plan.",
    "Pay for the recharge.",
]


def is_phone_recharge(need: str, text: str) -> bool:
    """The need is what the model wants to look up. It sometimes leaves that out."""
    if not re.match(r"(recharge|top ?up)\b", need):
        if need or not re.search(r"(recharge|रिचार्ज|रीचार्ज) (kar|कर)", text.lower()):
            return False
    both = f"{need} {text}".lower()
    other = r"\b(tv|dth|wi-?fi|broadband)\b|fastag|metro|meter|टीवी|मेट्रो|मीटर|फास्टैग"
    phone = r"phone|mobile|\b(jio|airtel|vi|bsnl)\b|मोबाइल|[फ\u095e]\u093c?ोन"
    return bool(re.search(phone, both)) and not re.search(other, both)


# Steers the model to labels dates.py knows. Not checked here, so an odd label costs only the date.
# "yesterday" gives no date. Without that word, the model calls the day today or tomorrow.
DUE = (
    "^(yesterday|day before yesterday"
    "|today|tomorrow|day after tomorrow|(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day"
    "|in [0-9]{1,3} (days|weeks)|[0-9]{1,2}(st|nd|rd|th)|end of month"
    f"|[0-9]{{1,2}} ({'|'.join(calendar.month_name[1:])}))$"
)

# "Days" in each language. The model sometimes makes "the 3rd" out of "for 3 days".
COUNT_OF_DAYS = re.compile(
    r"\bdays|\bdin|दिन|दिवस|দিন|દિવસ|ದಿನ|ദിവസ|ଦିନ|ਦਿਨ|நாள்|நாளா|நாட்கள்|రోజు", re.IGNORECASE
)


# English words only, so that no number can end up in it
LOOKUP = "^[A-Za-z][A-Za-z &'.-]{2,79}$"


def is_in(script: str, text: str) -> bool:
    return any(unicodedata.name(c, "").startswith(script) for c in text)


def one_line(text: str) -> str:
    """English often starts in lower case, like the examples in the rules."""
    text = " ".join(text.split())
    return text[:1].upper() + text[1:]


type Text = Annotated[str, AfterValidator(one_line)]  # what the user reads


def is_said(words: str, text: str) -> bool:
    words, text = (" ".join(part.lower().split()) for part in (words, text))
    return f" {words}" in f" {text}"  # or कल is found in निकल


# Without the pattern a draft is often in the user's language, and then it is not translated.
ENGLISH = {"type": "string", "pattern": "^[ !#-~]+$"}
LINES = {"type": "array", "items": ENGLISH, "minItems": 1, "maxItems": 8}


class PlannedDraft(BaseModel):
    kind: Literal["casual", "formal"]
    to: Text | None
    to_en: Annotated[Text, WithJsonSchema(ENGLISH)] | None
    # Where only a list is allowed for a chat message, the model sometimes writes endless blanks.
    text_en: Annotated[
        list[str],
        Field(min_length=1, max_length=8),
        BeforeValidator(lambda text: [text] if isinstance(text, str) else text),
        WithJsonSchema({"anyOf": [ENGLISH, LINES]}),
    ]

    @property
    def is_to_someone_known(self) -> bool:
        """Then no website helps, though the model often looks one up for a complaint to a society."""
        known = re.search(r"\b(society|landlord|boss)\b", self.message, re.IGNORECASE)
        return self.kind == "casual" or bool(known)

    @property
    def message(self) -> str:
        # Some come with a number or a label.
        label = r"^(\d+[.)]|(Greeting|Paragraph|Body|End|Closing)( \d)?:) "
        lines = [re.sub(label, "", line.strip()) for line in self.text_en]
        if self.kind == "formal":
            return "\n\n".join(lines)
        text = " ".join(re.sub(r"\w$", r"\g<0>.", line) for line in lines)  # some lack a full stop
        # Nobody signs a chat message.
        text = re.sub(r"[^.!?]*\[your name\]\W*$", "", text, flags=re.IGNORECASE)
        if self.to and self.to_en:  # write_draft puts it in front, so not again as in "Hi Dadi,"
            name = rf"\b{re.escape(self.to_en)}( ji)?\b"
            text = re.sub(rf"^((hi|hey|hello|dear|to) )?{name}\W*", "", text, flags=re.IGNORECASE)
            before = r"(\W|\b(to|my|dear)\b)*"
            text = re.sub(rf"{before}{name}(?=[,.!?])", "", text, flags=re.IGNORECASE)
        return " ".join(text.split())

    @property
    def text(self) -> str:
        """What db.Draft keeps."""
        if self.kind == "formal" or not self.to or not self.to_en:
            return self.message
        return f"{self.to}\n{self.to_en}\n{self.message}"


class Plan(BaseModel):
    title: Text | None
    intent: Literal["add_task", "draft_message", "complete_task", "list_today", "other"]
    day_said: str | None
    due: Annotated[str, WithJsonSchema({"type": "string", "pattern": DUE})] | None
    category: Literal["bill", "message", "document", "errand", "health", "other"]
    # Where null is not allowed, the model sometimes writes endless blanks instead.
    first_step: Text | None
    # Not used, as Saathi opens the website. With no place of its own, it ends up in the steps.
    opening: str | None
    steps: Annotated[list[Text], Field(min_length=1, max_length=3)] | None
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
        if self.intent == "list_today" and self.lookup:
            raise ValueError("this is add_task, as list_today is only about the chores they have")
        if self.is_about_list:
            return self
        if self.intent == "add_task" and self.draft:  # it wrote one, so the user should get it
            self.intent = "draft_message"
        if not self.reply.strip():
            raise ValueError("noted is empty, or for other, answer is empty")
        # Or Saathi says that it noted a chore, while nothing is saved.
        if self.intent == "other" and (self.title or self.lookup or "?" not in self.reply):
            raise ValueError("this is add_task, or answer must ask what they are putting off")
        if self.intent != "other" and not self.title:
            raise ValueError("a chore needs a title")
        if self.intent == "add_task" and not (self.first_step and self.steps):
            raise ValueError("add_task needs a first_step and steps")
        if self.intent == "draft_message":
            if not self.draft or not self.draft.message:
                raise ValueError("draft_message needs a draft")
            about_it = r"(tell|ask|inform) (?!me\b)|subject:"
            is_chat = self.draft.kind == "casual"
            if is_chat and re.match(about_it, self.draft.message, re.IGNORECASE):
                raise ValueError("text_en must be the message itself, like: I will be late today.")
            if len(self.draft.message) > DRAFT_LIMITS[self.draft.kind]:
                raise ValueError("the draft is too long")
        return self

    @property
    def is_about_list(self) -> bool:
        """Answered from the chores they have, so nothing else in this plan is used."""
        return self.intent in ("complete_task", "list_today")

    @property
    def reply(self) -> str:
        return (self.answer if self.intent == "other" else self.noted) or ""

    def is_in(self, script: str) -> bool:
        if self.is_about_list:
            return True
        parts = [self.reply]
        if self.intent != "other":
            parts.append(self.title)
        if self.intent == "add_task":  # a draft gets steps of its own
            parts += [self.first_step, *self.steps]
        return all(is_in(script, part) for part in parts)

    # The model makes up days and names, so their own words for them must be in what they said.
    def due_phrase(self, text: str) -> str | None:
        due, day_said = self.due or "", self.day_said or ""
        # In a letter, "2 days" is how long the leave is or the power is out, and not when it is due.
        is_length = due.startswith("in ") or (due[:1].isdigit() and COUNT_OF_DAYS.search(day_said))
        if not day_said or (self.intent == "draft_message" and is_length):
            return None
        if not is_said(day_said, text):
            return text
        # settle_kal took out the Hindi days that are over, so one that is left is still to come.
        return day_said if re.search(r"(?<!\S)(कल|परसो)", day_said) else self.due

    def need(self, text: str) -> str:
        """What OpenRouter may know about the chore. Nothing about messages to people they know."""
        is_message = self.intent == "draft_message" and self.draft.is_to_someone_known
        if not self.lookup or is_message:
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
        f"(Write title, first_step, opening, steps, to, noted and answer in {language}."
        " Write text_en and lookup in English.)"
    )
    messages = [
        {"role": "system", "content": SYSTEM.format(language=language)},
        {"role": "user", "content": f"{state['text']}\n\n{remind}"},
    ]
    planned = None
    for _ in range(2):
        try:
            answer = await sarvam.chat(messages, Plan.model_json_schema(), 800)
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
            {"role": "assistant", "content": " ".join(answer.split())},
            {
                "role": "user",
                "content": f"That JSON was wrong: {problem}\nSend the corrected JSON.",
            },
        ]
    return {"plan": planned}


async def plan(state: State) -> State:
    """Saves the task. A chore the model could not plan is kept as a plain note."""
    planned = state["plan"]
    if planned and planned.intent not in ("add_task", "draft_message"):
        if state["source"] == "voice":
            return {"task_id": None}
        planned = None  # a photographed bill is always a chore
    need = planned.need(state["text"]) if planned else ""
    is_draft = planned and planned.intent == "draft_message"
    steps = [planned.first_step, *planned.steps] if planned and not is_draft else []
    if is_draft:
        lines = DRAFT_STEPS[planned.draft.kind]
        steps = await asyncio.gather(
            *(sites.in_language(line, state["language"]) for line in lines)
        )
    elif steps and state["source"] == "doc":  # the model tells them to find the bill first
        steps[0] = await sites.in_language(CHECK_BILL, state["language"])
    elif steps and is_phone_recharge(need, state["text"]):
        need = need or "recharge phone"
        steps = await asyncio.gather(
            *(sites.in_language(line, state["language"]) for line in RECHARGE_STEPS)
        )
    said = settle_kal(state["text"], today())
    due = resolve_due(planned.due_phrase(said) if planned else said, today())
    if is_draft and due and due < today():
        due = None  # the message is about that day
    task = db.Task(
        owner=state["owner"],
        title=planned.title if planned else state["text"],
        title_lang=state["language"],
        due_date=due,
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
    """Writes the draft in the user's language, or answers from their chores. Nothing is ever sent."""
    planned = state["plan"]
    if not state["task_id"] and planned.intent == "list_today":
        return {"reply": await whats_left(state["owner"], state["language"])}
    if not state["task_id"] and planned.intent == "complete_task":
        return await tick_off(state["owner"], state["language"], state["text"])
    if not state["task_id"] or not planned or planned.intent != "draft_message":
        return {}
    draft = db.Draft(
        task_id=state["task_id"],
        kind=planned.draft.kind,
        lang=state["language"],
        text_en=planned.draft.text,
        body="",
    )
    try:
        draft.body = await write_draft(draft)
    except sarvam.SarvamError as e:
        log.warning("draft left in English: %s", e)
        draft.lang = "en-IN"
        draft.body = await write_draft(draft)
    with Session(db.engine) as session:
        session.add(draft)
        session.commit()
    return {}


async def write_draft(draft: db.Draft) -> str:
    """Casual goes through Mayura, formal through Sarvam Translate, which has one script."""
    text, name = draft.text_en, ""
    if draft.kind == "casual" and "\n" in text:
        # Mayura makes a grandfather out of a grandmother, so it never sees what they call them.
        own, roman, text = text.split("\n")
        name = (roman if draft.lang == "en-IN" or draft.script == "roman" else own) + ", "
    if draft.lang == "en-IN":
        return name + text
    if draft.kind == "casual" and draft.lang in sarvam.VOICES:
        return name + await sarvam.mayura(text, draft.lang, "en-IN", draft.script)
    body = await sarvam.sarvam_translate(text, draft.lang, "en-IN")
    if body.strip() != text.strip():
        return name + body
    # Sarvam Translate sometimes hands a letter back in English. Smaller pieces get through.
    paragraphs = text.split("\n\n")
    pieces = [sarvam.sarvam_translate(p, draft.lang, "en-IN") for p in paragraphs if p.strip()]
    body = "\n\n".join(await asyncio.gather(*pieces))
    if body.strip() == text.strip():
        raise sarvam.SarvamError("Sarvam Translate returned the letter untranslated.")
    return body


async def reply(state: State) -> State:
    if state.get("reply"):
        return {}
    if state["plan"]:
        return {"reply": state["plan"].reply}
    return {"reply": await say("I saved it as a note.", state["language"])}


LIST = """You are Saathi, a warm woman who helps a friend with the chores they keep putting off.
Write reply in {language}, in its own script, in simple everyday words, and in the polite form that goes with {you}. It is read out loud, so use no lists or symbols.
"""

LEFT = """They want to hear what is left to do. Tell them in 2 to 4 short sentences, 45 words at most.
First say how many chores are left. Then name each chore below, in the same order.{days}
Then tell them the one small step to do now."""
# Without a day to say, this makes the model say "today".
DAYS = " Where one has a day, say when it is due or was due, the way people say it at home."

DONE = """They say that they have done a chore. Their list:
{chores}
chore: the one on the list that they have done, even if they name it a little differently. If more than one fits, the first of them. "another chore" if what they did is not on the list. "no chore named" if they only say that it is done.
reply: one short sentence that praises them for this chore, and nothing else."""
# The word please keeps the translations polite.
NOT_FOUND = "That chore is not on the list. Please tell me again which chore is done."
NOTHING_LEFT = "Nothing is left to do. Please tell me which chore comes next."


def pending(owner: str) -> list[db.TaskOut]:
    return [task for task in db.tasks_of(owner) if task.status == "pending"]


async def whats_left(owner: str, language: str) -> str:
    """The chores that are left as about 20 seconds of speech, the most urgent first."""
    tasks = pending(owner)
    if not tasks:
        return await sites.in_language(NOTHING_LEFT, language)
    chores = [
        f"{task.title} ({in_words(task.due_date, today())})" if task.due_date else task.title
        for task in tasks[:4]
    ]
    first = next((step.text for step in tasks[0].steps if not step.done), tasks[0].title)
    facts = [
        f"Chores left: {len(tasks)}",
        "The most urgent:",
        *chores,
        f"Small step to do now: {first}",
    ]
    rules = LIST.format(language=LANGUAGES[language][0], you=YOU[language])
    rules += LEFT.format(days=DAYS if any(task.due_date for task in tasks[:4]) else "")
    return (await converse(rules, "\n".join(facts), language)).reply


async def tick_off(owner: str, language: str, said: str) -> State:
    """Marks the chore done that they say they have done."""
    tasks = pending(owner)
    ids = {task.title: task.id for task in reversed(tasks)}  # of two alike, the most urgent one
    titles = "\n".join(task.title for task in tasks)
    rules = LIST.format(language=LANGUAGES[language][0], you=YOU[language])
    chore = Literal[*ids, "another chore", "no chore named"]
    answer = await converse(rules + DONE.format(chores=titles), said, language, chore=(chore, ...))
    if answer.chore not in ids:
        return {"reply": await sites.in_language(NOT_FOUND, language)}
    with Session(db.engine) as session:
        session.get(db.Task, ids[answer.chore]).status = "done"
        session.commit()
    return {"reply": answer.reply, "task_id": ids[answer.chore]}


async def converse(
    rules: str, said: str, language: str, lines: Iterable[dict] = (), remind: str = "", **decides
) -> BaseModel:
    """A quick answer from Sarvam 105B: what it decides, and then the reply that fits it."""
    name, script = LANGUAGES[language]
    shape = create_model("Answer", **decides, reply=(str, ...))
    messages = [
        {"role": "system", "content": rules},
        *lines,
        {"role": "user", "content": f"{said}\n\n(Write reply in {name}.{remind})"},
    ]
    answer = None
    for _ in range(2):
        sent = await sarvam.chat(
            messages, shape.model_json_schema(), 500, "sarvam-105b-conversations"
        )
        try:
            answer = shape.model_validate_json(sent)
        except ValidationError as e:
            log.warning("bad reply: %s", [error["type"] for error in e.errors()])
            continue
        if is_in(script, answer.reply):
            break
        log.warning("a reply was not in %s", name)
    if not answer:
        raise sarvam.SarvamError("Saathi lost the thread. Please say that again.")
    return answer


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
