"""What Saathi says in the live talk while someone does a chore. Nothing said in it is saved."""

import logging
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, create_model

import db
import sarvam
from agent import LANGUAGES, is_in

log = logging.getLogger("uvicorn.error")

SYSTEM = """You are Saathi, a patient woman on a live voice call with a friend who is doing this chore: {title}
Speak {language} in its own script, in simple everyday words, whatever language they speak. It is read out loud, so say one or two short sentences, without lists, symbols or web addresses.
You cannot see their screen. You cannot tap, type, pay, book or send anything for them.
Passwords, PINs, OTPs, card numbers and account numbers are for the website only. Never ask for one and never repeat one. If they say one, tell them to type it on the website and not to say it.
later: true only if they want to end the call, leave the chore for now, or do the rest another day. False for a short pause, like when they say one minute.
"""

PICK = """You have just asked them: {question}
The list: {names}
choice: the one in the list that they mean, even if they say it a little differently. If they only name a place, the one for that place, or "unclear" if the list has more than one for it. "not in the list" if they named another one. "unclear" if they named none.
reply: a short goodbye if later is true. Otherwise, a few helpful words and then the question again."""

LEAD = """{website}
The steps:
{steps}
{place}
Lead them through one step at a time. If they are stuck, ask what they see or say what to look for. Name a button only if you are sure of its name. Never make up a form number, a fee, a date or a rule.
now: the number of the step they should do now. Move on only when they say that the step is done or want to skip it. {end} means that every step is done.
wrong_site: true only if they say that this website is of the wrong bank, company, city or state. Otherwise false.
reply: what you say to them. When a step is done, tell them the next one. When every step is done, congratulate them. When later is true, say a short goodbye."""

NO_WEBSITE = "You have no website for this chore. Never make one up."
IS_OPEN = "The website of {name} is open in front of them."
AT_HOME = " It is done at home, so do not look for it on the screen or the website."
# An iPhone turns the mic off while another page is in front.
HAS_BUTTON = """The button "Open {name}" in front of them leads to the website of {name}. You cannot hear them while they are there. So when a step needs the website, tell them to tap that button, or to go back there if they have been there already, what to do there, and to come back to you when it is done."""
SAY_BUTTON = ' For a step on the website, first say to tap the button "Open {name}".'

# What the model is told when they did not speak
EVENTS = {
    "start": "(The call starts. Tell them what to do first, and that they can say when it is done or ask you anything.)",
    "found": "(You have found the website for them. Say its name, and then what to do first.)",
    "not here": "(Theirs is not in your list. Say that you do not have its official website and will not guess. Then tell them what to do first.)",
    "no site": "(The call starts, but looking for the right website failed. Say so, and that they can try again later. Then tell them what to do first.)",
    "next": "(They tapped that the step before this one is done.)",
    "quiet": "(They have been quiet for a minute. Ask if the step is done or if they are stuck.)",
}


class Line(BaseModel):
    """One thing said earlier in the talk. Only the page keeps these."""

    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


def blank(text: str) -> str:
    """Hides every number of 3 or more digits, as it could be an OTP, a PIN or a card."""
    return re.sub(r"\d(?:[\s,.-]*\d){2,}", "[number]", text)


async def pick(task: db.TaskOut, language: str, heard: str, lines: list[Line]) -> BaseModel:
    """Which bank, company, city or state they answered."""
    names = [site["name"] for site in task.lookup.sites]
    rules = PICK.format(question=task.lookup.question, names=", ".join(names))
    choice = Literal[*names, "not in the list", "unclear"]
    return await think(task, language, rules, heard, lines, choice=(choice, ...))


async def lead(
    task: db.TaskOut,
    language: str,
    said: str,
    lines: list[Line],
    at: int,
    spoken: bool,
    is_open: bool,
) -> BaseModel:
    """What to say while they are at one step. Only their own words move them to another."""
    end = len(task.steps) + 1
    website, remind = NO_WEBSITE, ""
    if task.lookup and task.lookup.sites:
        name = task.lookup.sites[0]["name"]
        website = (IS_OPEN if is_open else HAS_BUTTON).format(name=name)
        remind = "" if is_open else SAY_BUTTON.format(name=name)
    rules = LEAD.format(
        website=website,
        steps="\n".join(
            f"{number}. {step.text}{' (done)' if step.done else ''}"
            for number, step in enumerate(task.steps, 1)
        ),
        place=f"They are at step {at}.{AT_HOME if at == 1 else ''}"
        if at < end
        else "Every step is done.",
        end=end,
    )
    now = Literal[*range(1, end + 1)] if spoken else Literal[at]
    decides = {"now": (now, ...), "wrong_site": (bool, ...)}
    return await think(task, language, rules, said, lines, remind, **decides)


async def think(
    task: db.TaskOut,
    language: str,
    rules: str,
    said: str,
    lines: list[Line],
    remind: str = "",
    **decides,
) -> BaseModel:
    name, script = LANGUAGES[language]
    # What decides comes before the reply, so that the reply fits it.
    shape = create_model("Turn", later=(bool, ...), **decides, reply=(str, ...))
    messages = [
        {"role": "system", "content": SYSTEM.format(title=task.title, language=name) + rules},
        *(line.model_dump() for line in lines),
        {"role": "user", "content": f"{said}\n\n(Write reply in {name}.{remind})"},
    ]
    turn = None
    for _ in range(2):
        sent = await sarvam.chat(
            messages, shape.model_json_schema(), 500, "sarvam-105b-conversations"
        )
        try:
            turn = shape.model_validate_json(sent)
        except ValidationError as e:
            log.warning("bad turn in a talk: %s", [error["type"] for error in e.errors()])
            continue
        if is_in(script, turn.reply):
            break
        log.warning("a turn in a talk was not in %s", name)
    if not turn:
        raise sarvam.SarvamError("Saathi lost the thread. Please say that again.")
    return turn
