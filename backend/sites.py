"""Finds the websites a chore needs, with a small model on OpenRouter.

The model only picks from sites.csv, a list checked by hand, so it cannot make up an address.
"""

import asyncio
import csv
import json
import logging
import os
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote_plus

import httpx
from fastapi import HTTPException
from pydantic import BaseModel

import sarvam

log = logging.getLogger("uvicorn.error")
http = httpx.AsyncClient(base_url="https://openrouter.ai/api/v1", timeout=30)

type Site = dict[str, str]

# Free ones. When the first is busy, OpenRouter tries the next.
MODELS = ["nvidia/nemotron-3.5-super-vl:free", "particle-ai/particle-1:free", "openrouter/free"]

with open(Path(__file__).with_name("sites.csv"), encoding="utf-8", newline="") as file:
    SITES = {site["name"]: site for site in csv.DictReader(file)}

# The kinds in sites.csv that people have one of: when it is needed, how to ask which one, and the
# site for someone whose own is not in the list.
KINDS = {
    "bank": ("account, card or loan at a bank", "Which bank do you use for this?", ""),
    "electricity": (
        "electricity bill, power cut, new meter",
        "Which company sends your electricity bill?",
        "Bharat Connect",
    ),
    "gas": ("gas cylinder, piped gas", "Which company is your gas from?", "Bharat Connect"),
    "water": (
        "water bill, no water, new water connection",
        "Which city do you live in?",
        "Bharat Connect",
    ),
    "phone": (
        "mobile recharge, phone or internet bill, SIM, slow internet",
        "Which company is your phone or internet from?",
        "Bharat Connect",
    ),
    "tv": ("TV recharge or problem", "Which company is your TV connection from?", "Bharat Connect"),
    "insurance": (
        "premium or claim for insurance they already have",
        "Which company is your insurance from?",
        "Bharat Connect",
    ),
    "city": (
        "property tax, garbage, drains, street lights, building permission",
        "Which city do you live in?",
        "",
    ),
    "state": (
        "income, caste, residence or marriage certificate, land records",
        "Which state do you live in?",
        "",
    ),
}
GENERAL = [site["name"] for site in SITES.values() if not site["kind"]]

SYSTEM = f"""You help people in India get chores done online. Read the chore and fill in the JSON.

sites: the websites from the list below where this chore can be done, the most useful first. One is often enough. Never pick more than 2. Send none if no site fits, and never pick one that only sounds a little alike.

company: if the chore is done with the person's own bank, company, city or state, its kind, even if the chore names it. Otherwise leave it empty. The kinds:
{chr(10).join(f"{kind}: {use}" for kind, (use, _, _) in KINDS.items())}

nearby: if they have to visit a shop or an office, or call a worker home, its kind in 1 to 3 English words, like shoe repair shop. Otherwise leave it empty.

The websites:
{chr(10).join(f"{name}: {SITES[name]['what']}" for name in GENERAL)}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "sites": {"type": "array", "items": {"type": "string", "enum": GENERAL}, "maxItems": 2},
        "company": {"type": "string", "enum": ["", *KINDS]},
        "nearby": {"type": "string"},
    },
    "required": ["sites", "company", "nearby"],
    "additionalProperties": False,
}


class Answer(BaseModel):
    sites: list[str]
    company: str
    nearby: str


def tidy(need: str) -> str:
    """Leaves out every word with a digit, as it could be an account, a phone number or an amount."""
    words = [word for word in need.lower().split() if not any(c.isdigit() for c in word)]
    return " ".join(words)[:80]


async def find(need: str, language: str, again: bool = False) -> tuple[str | None, list[Site]]:
    """The websites for a chore. If it depends on their bank or company and the chore does not
    name it, or it was wrong the first time, this gives a question and the ones to choose from.
    """
    kind = (await look_up(need))["company"]
    if kind not in KINDS:
        return None, await settle(need, language)
    of_kind = [site for site in SITES.values() if site["kind"] == kind]
    named = [
        (len(said), site["name"])
        for site in of_kind
        for said in site["said"].split("|")
        if re.search(rf"\b{re.escape(said)}\b", need)
    ]
    if named and not again:  # the longest: "state bank of india" is not "bank of india"
        return None, await settle(need, language, max(named)[1])
    return await in_language(KINDS[kind][1], language), [tell(site) for site in of_kind]


async def settle(need: str, language: str, company: str = "") -> list[Site]:
    """The websites once it is clear which company it is, or that it is not in the list."""
    answer = await look_up(need)
    _, _, instead = KINDS.get(answer["company"], ("", "", ""))
    names = dict.fromkeys([company or instead, *answer["sites"]])
    found = [SITES[name] for name in names if name in SITES]
    if nearby := answer["nearby"].strip()[:40]:
        found.append(
            {
                "name": "Google Maps",
                "address": "https://www.google.com/maps/search/?api=1&query="
                + quote_plus(f"{nearby} near me"),
                "phone": "",
                "what": f"Find the nearest {nearby}",
            }
        )
    lines = await asyncio.gather(*(in_language(site["what"], language) for site in found))
    return [{**tell(site), "what": line} for site, line in zip(found, lines, strict=True)]


def tell(site: Site) -> Site:
    return {field: site[field] for field in ("name", "address", "phone", "what")}


searching: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def look_up(need: str) -> dict:
    """Asks OpenRouter once for each chore, even if the page asks twice at the same time."""
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": need}]
    async with searching[need]:
        return await sarvam.cached("sites", json.dumps(messages).encode(), lambda: ask(messages))


async def ask(messages: list[dict]) -> dict:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise HTTPException(503, "OPENROUTER_API_KEY is not set. Add it to .env and restart.")
    body = {
        "models": MODELS,
        "messages": messages,
        "max_tokens": 1500,
        "temperature": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA},
        },
        "provider": {"require_parameters": True},
    }
    try:
        response = await http.post(
            "/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return Answer.model_validate_json(content).model_dump()
    except (httpx.HTTPError, ValueError, LookupError) as e:
        log.warning("no websites found: %r", e)
        raise HTTPException(502, "Saathi could not look for websites. Try again later.") from e


async def in_language(text: str, language: str) -> str:
    """Kept in the cache, as the same lines come up again and again."""
    if language == "en-IN" or not text:
        return text
    try:
        return await sarvam.cached(
            f"sites:{language}",
            text.encode(),
            lambda: sarvam.sarvam_translate(text, language, "en-IN"),
        )
    except sarvam.SarvamError as e:
        log.warning("website line left in English: %s", e)
        return text
