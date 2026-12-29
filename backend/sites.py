"""Finds the websites a chore needs, with a small model on OpenRouter.

The model only picks from sites.csv, a list checked by hand, so it cannot make up an address.
"""

import asyncio
import csv
import json
import logging
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote_plus

import httpx
from fastapi import HTTPException
from pydantic import BaseModel

import sarvam

log = logging.getLogger("uvicorn.error")
http = httpx.AsyncClient(base_url="https://openrouter.ai/api/v1", timeout=10)

type Site = dict[str, str]

# Free ones. When the first is busy, OpenRouter tries the next.
MODELS = ["nvidia/nemotron-3.5-super-vl:free", "particle-ai/particle-1:free", "openrouter/free"]


def read(name: str, key: str) -> dict[str, dict[str, str]]:
    with open(Path(__file__).with_name(name), encoding="utf-8", newline="") as file:
        return {row[key]: row for row in csv.DictReader(file)}


SITES = read("sites.csv", "name")
# The very page for a common chore, by its address, and what someone sees there.
PAGES = read("pages.csv", "address")

# The kinds in sites.csv that people have one of: when it is needed, how to ask which one, and the
# site for someone whose own is not in the list.
KINDS = {
    "bank": ("account, credit card or loan at a bank", "Which bank is it?", ""),
    "electricity": (
        "electricity bill, power cut, new meter",
        "Which company sends your electricity bill?",
        "Bharat Connect",
    ),
    "gas": ("gas cylinder, piped gas", "Which company is your gas from?", "Bharat Connect"),
    "water": (
        "water bill, no water, new water connection",
        "Which city is your home in?",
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
        "property tax, house tax, garbage, drains, street lights, building permission",
        "Which city is your home in?",
        "",
    ),
    "state": (
        "income, caste, residence or marriage certificate, land records",
        "Which state is your home in?",
        "",
    ),
}
GENERAL = [site["name"] for site in SITES.values() if not site["kind"]]
# The longest first: "state bank of india" and not only "bank of india"
NAMES = sorted(
    {
        re.escape(said)
        for site in SITES.values()
        if site["kind"]
        for said in site["said"].split("|")
    },
    key=len,
    reverse=True,
)

SYSTEM = f"""You help people in India get chores done online. Read the chore and fill in the JSON.

company: whose website the chore needs, even if the chore names it. One of:
everyone: the same website for everyone, like for a passport, Aadhaar, PAN, PF balance or withdrawal, pension, income tax, driving licence, birth certificate, train, doctor, shopping, a lost phone or a worker who comes home
{chr(10).join(f"{kind}: {use}" for kind, (use, _, _) in KINDS.items())}

sites: the websites from the list below where this chore can be done, the most useful first. One is often enough. Never pick more than 2. Send none if no site fits, and never pick one that only sounds a little alike.

nearby: if they have to visit a shop or an office, or call a worker home, its kind in 1 to 3 English words, like shoe repair shop. Otherwise leave it empty.

The websites:
{chr(10).join(f"{name}: {SITES[name]['what']}" for name in GENERAL)}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "company": {"type": "string", "enum": ["everyone", *KINDS]},
        "sites": {"type": "array", "items": {"type": "string", "enum": GENERAL}, "maxItems": 2},
        "nearby": {"type": "string"},
    },
    "required": ["company", "sites", "nearby"],
    "additionalProperties": False,
}


class Answer(BaseModel):
    company: str
    sites: list[str]
    nearby: str


# Words that do not tell one website from another
COMMON = set(
    "a an and any apply at book buy by change complain complaint for from get in new of on online"
    " or order renew send the to update with your my".split()
)


def words(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall("[a-z]+", text.lower())} - COMMON


USES = {name: words(f"{name} {SITES[name]['what']}") for name in GENERAL}
USES |= {kind: words(f"{kind} {use}") for kind, (use, _, _) in KINDS.items()}
SEEN = Counter(word for uses in USES.values() for word in uses)


def guess(need: str) -> dict | None:
    """What shares the rarest words with the chore, for when no free model answers."""

    def fit(name: str) -> float:
        shared = sum(1 / SEEN[word] for word in words(need) & USES[name])
        return 2 * shared if name in KINDS else shared  # they are asked which one, so it is safer

    best = max(USES, key=fit)
    return {"company": best, "sites": [best], "nearby": ""} if fit(best) >= 0.5 else None


def tidy(need: str, keep_names: bool = True) -> str:
    """Leaves out every word with a digit, as it could be an account, a phone number or an amount.

    Without names, the page asks which bank, company or city it is.
    """
    need = need.lower()
    if not keep_names:
        need = re.sub(rf"\b({'|'.join(NAMES)})\b", "", need)
    words = [word for word in need.split() if not any(c.isdigit() for c in word)]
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
    return [
        {**tell(site), "what": line, "address": page_for(site, need)}
        for site, line in zip(found, lines, strict=True)
    ]


def named(heard: str, names: list[str]) -> str | None:
    """The one in the list they said and nothing else. The model mixes up UPPCL and UPCL."""
    said = heard.lower().strip(" .,!?।")
    found = [name for name in names if said in SITES[name]["said"].split("|")]
    return found[0] if len(found) == 1 else None


def page_for(site: Site, need: str) -> str:
    """Home pages are crowded, so go straight to the page for the chore where one is known."""
    for address, page in PAGES.items():
        if page["name"] == site["name"] and re.search(page["need"], need):
            return address
    return site["address"]


def tell(site: Site) -> Site:
    return {field: site[field] for field in ("name", "address", "phone", "what")}


searching: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def look_up(need: str) -> dict:
    """Asks OpenRouter once for each chore, even if the page asks twice at the same time."""
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": need}]
    async with searching[need]:
        try:
            return await sarvam.cached(
                "sites", json.dumps(messages).encode(), lambda: ask(messages)
            )
        except HTTPException:
            if guessed := guess(need):
                return guessed
            raise


async def ask(messages: list[dict]) -> dict:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise HTTPException(503, "OPENROUTER_API_KEY is not set. Add it to .env and restart.")
    body = {
        "models": MODELS,
        "messages": messages,
        "max_tokens": 300,
        "temperature": 0,
        "reasoning": {"enabled": False},  # 2 seconds instead of 5 to 25, with the same answers
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA},
        },
        "provider": {"require_parameters": True},
    }
    for is_last in False, True:
        try:
            response = await http.post(
                "/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return Answer.model_validate_json(content).model_dump()
        except (httpx.HTTPError, ValueError, LookupError) as e:
            log.warning("no websites found: %r", e)
            if is_last:
                message = "Saathi could not look for websites. Try again later."
                raise HTTPException(502, message) from e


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
