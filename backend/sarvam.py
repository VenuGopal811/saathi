"""One function per Sarvam product. Every call is written to CallLog.

Prices and limits come from docs.sarvam.ai, read on 26 Dec 2026.
"""

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import httpx
from dotenv import load_dotenv
from sqlmodel import Session, func, select

import db

load_dotenv()  # looks for .env in this folder and the ones above it
log = logging.getLogger("uvicorn.error")

# shortcut: one daily limit shared by everyone, give each visitor their own if strangers use it up
DAILY_CREDITS = float(os.environ.get("DAILY_CREDITS", 100))

# Retries cover failed connections only, so no call is ever billed twice.
http = httpx.AsyncClient(
    base_url="https://api.sarvam.ai",
    timeout=60,
    transport=httpx.AsyncHTTPTransport(retries=2, limits=httpx.Limits(keepalive_expiry=60)),
)

# Bulbul v4 Flash voices are tuned per language, so each language gets its own.
VOICES = {
    "hi-IN": "simran_hi_assistant",
    "en-IN": "simran_en_conversation",
    "bn-IN": "roopa_bn_conversational",
    "gu-IN": "pooja_gu_conversational",
    "kn-IN": "chaitra_kn_conversation",
    "ml-IN": "sreejith_ml_customer",
    "mr-IN": "ishita_mr_conversational",
    "od-IN": "ipsita_or_customer",
    "pa-IN": "anand_pa_conversation",
    "ta-IN": "nila_ta_customer",
    "te-IN": "kavitha_te_conversation",
}


class SarvamError(Exception):
    """A Sarvam call failed. The message is safe to show to the user."""


@asynccontextmanager
async def _logged(product: str):
    row = db.CallLog(product=product)
    start = time.perf_counter()
    try:
        yield row
        row.ok = True
    except (httpx.HTTPError, TimeoutError) as e:
        row.ok = False
        raise SarvamError(f"Could not reach Sarvam ({product}).") from e
    finally:
        row.ms = round((time.perf_counter() - start) * 1000)
        with Session(db.engine) as session:
            session.add(row)
            session.commit()


def credits_used(days: int | None = None) -> float:
    """Estimated credits, over the last days or in total."""
    credits = select(func.sum(db.CallLog.credits))
    if days:
        credits = credits.where(db.CallLog.at > datetime.now(UTC) - timedelta(days=days))
    with Session(db.engine) as session:
        return round(session.exec(credits).one() or 0, 2)


@asynccontextmanager
async def _open(method: str, path: str, **kwargs):
    key = os.environ.get("SARVAM_API_KEY")
    if not key:
        raise SarvamError("SARVAM_API_KEY is not set. Add it to .env and restart.")
    if credits_used(days=1) >= DAILY_CREDITS:
        raise SarvamError("Saathi has done all it can for today. Please try again tomorrow.")
    headers = {"api-subscription-key": key}
    async with http.stream(method, path, headers=headers, **kwargs) as response:
        if response.is_error:
            await response.aread()
            log.warning("Sarvam returned %s: %s", response.status_code, response.text[:300])
            if response.status_code == 429:
                raise SarvamError("Saathi is busy. Please try again in a minute.")
            raise SarvamError(f"Sarvam could not do this ({response.status_code}). Try again.")
        yield response


async def _request(method: str, path: str, **kwargs) -> dict:
    async with _open(method, path, **kwargs) as response:
        await response.aread()
        return response.json()


async def cached[T](
    product: str, file: bytes, call: Callable[[], Awaitable[T]], keep: bool = True
) -> T:
    """Pays for the same thing once. The answer must be something JSON can hold."""
    if not keep:  # a guest's
        return await call()
    key = f"{product}:{sha256(file).hexdigest()}"
    with Session(db.engine) as session:
        if hit := session.get(db.Cache, key):
            return json.loads(hit.value)
    result = await call()
    with Session(db.engine) as session:
        session.merge(db.Cache(key=key, value=json.dumps(result)))
        session.commit()
    return result


async def speech_to_text(audio: bytes, filename: str, content_type: str, keep: bool = True) -> dict:
    """Saaras v4. Returns transcript and language_code. Sarvam's limit is 30 s of audio."""
    return await cached(
        "saaras:v4", audio, lambda: _transcribe(audio, filename, content_type), keep
    )


async def hear(sound: bytes, names: list[str]) -> str:
    """Saaras v4 for a live talk: raw 16 kHz, 16-bit, mono sound. Never cached, so never kept.

    The names are ones that may come up, to spell them right.
    """
    names = [re.sub("[,;]", "", name)[:64] for name in names[:50]]  # Sarvam refuses a comma in one
    result = await _transcribe(
        sound,
        "talk.pcm",
        "application/octet-stream",
        seconds=len(sound) / 32_000,
        input_audio_codec="pcm_s16le",
        **({"keyterms": json.dumps(names)} if names else {}),
    )
    return result["transcript"]


async def _transcribe(
    audio: bytes, filename: str, content_type: str, seconds: float = 30, **options
) -> dict:
    """Recordings from the browser do not tell their length, so they are logged as the longest."""
    async with _logged("saaras:v4") as row:
        result = await _request(
            "POST",
            "/speech-to-text",
            files={"file": (filename, audio, content_type)},
            data={"model": "saaras:v4", "mode": "codemix", "language_code": "unknown", **options},
        )
        row.credits = seconds * 0.49 / 60
        return result


async def chat(
    messages: list[dict],
    schema: dict | None = None,
    max_tokens: int = 2048,
    model: str = "sarvam-105b",
) -> str:
    """Sarvam 105B. Give a JSON schema to get JSON back. Reasoning counts toward max_tokens.

    sarvam-105b-conversations is the same without reasoning, for a live talk.
    """
    options = {}
    if schema:
        options["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema, "strict": True},
        }
    async with _logged(model) as row:
        result = await _request(
            "POST",
            "/v2/chat/completions",
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": 0.2,
                **options,
            },
        )
        usage = result["usage"]
        row.credits = (usage["prompt_tokens"] * 10 + usage["completion_tokens"] * 25) / 1e6
        content = result["choices"][0]["message"]["content"]
        if not content:
            raise SarvamError("Sarvam 105B returned an empty reply. Try a higher max_tokens.")
        return content


async def text_to_speech(
    text: str, language_code: str | None = "hi-IN"
) -> AsyncIterator[bytes]:
    """Bulbul v4 Flash. Yields MP3 while it is being made, from up to 3,500 characters.

    Languages Bulbul lacks use the Hindi voice.
    """
    if language_code not in VOICES:
        language_code = "hi-IN"
    body = {
        "model": "bulbul:v4-flash",
        "text": text,
        "language_code": language_code,
        "speaker": VOICES[language_code],
    }
    async with (
        _logged("bulbul:v4-flash") as row,
        _open("POST", "/text-to-speech/stream", json=body) as response,
    ):
        row.credits = len(text) * 2 / 1000
        row.ok = True  # a listener who hangs up early is not a failed call
        async for part in response.aiter_bytes():
            yield part


async def read_fields(
    file: bytes, filename: str, content_type: str, schema: dict, keep: bool = True
) -> dict:
    """Sarvam Vision. Reads the schema's fields off one photo, with a confidence for each."""
    key = json.dumps(schema).encode() + file
    return await cached(
        "sarvam-vision-v1", key, lambda: _extract(file, filename, content_type, schema), keep
    )


async def _extract(file: bytes, filename: str, content_type: str, schema: dict) -> dict:
    async with _logged("sarvam-vision-v1") as row:
        job = await _request(
            "POST",
            "/doc-ai/v1/job/extract",
            files={"file": (filename, file, content_type)},
            data={"schema": json.dumps(schema), "mode": "basic"},
        )
        path = f"/doc-ai/v1/job/{job['job_id']}"
        async with asyncio.timeout(120):
            while (status := await _request("GET", f"{path}/status"))["status"] in (
                "pending",
                "running",
            ):
                await asyncio.sleep(1)
        if status["status"] not in ("completed", "partially_completed"):
            raise SarvamError(f"Sarvam Vision could not read the photo: {status['status']}")
        row.credits = 1.0  # one page, basic extract
        results = await _request("GET", f"{path}/results")
        return {
            "fields": results["result"],
            "confidence": {
                name: note.get("confidence", 0) for name, note in results["annotations"].items()
            },
        }


async def _translate(model: str, text: str, target: str, source: str, **options) -> str:
    async with _logged(model) as row:
        result = await _request(
            "POST",
            "/translate",
            json={
                "model": model,
                "input": text,
                "source_language_code": source,
                "target_language_code": target,
                **options,
            },
        )
        row.credits = len(text) * 2 / 1000
        return result["translated_text"]


async def mayura(text: str, target: str, source: str = "auto", script: str = "native") -> str:
    """Mayura, in a colloquial tone. The 11 languages in VOICES, up to 1,000 characters."""
    output_script = "roman" if script == "roman" else "fully-native"
    result = await _translate(
        "mayura:v1", text, target, source, mode="classic-colloquial", output_script=output_script
    )
    # In Roman script it once wrote "bahut" 90 times in a row.
    return re.sub(r"\b(\w+)( \1\b){4,}", r"\1", result)


async def sarvam_translate(text: str, target: str, source: str) -> str:
    """Sarvam Translate. 23 languages, up to 2,000 characters, formal tone."""
    return await _translate("sarvam-translate:v1", text, target, source)
