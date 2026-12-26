"""Calls each Sarvam product once with the real key. Costs about 1.5 rupees.

Run from backend/:  python -m scripts.smoke
"""

import asyncio
import sys
from pathlib import Path

from sqlmodel import Session, func, select

import db
import sarvam
from bill import read_bill

LINE = "Kal bijli ka bill bharna hai."


async def main() -> int:
    db.create_tables()
    with Session(db.engine) as session:
        last_id = session.exec(select(func.max(db.CallLog.id))).one() or 0

    async def speak_then_transcribe():
        audio = b"".join([piece async for piece in sarvam.text_to_speech(LINE)])
        print(f"     Bulbul made {len(audio)} bytes, sending them to Saaras")
        return await sarvam.speech_to_text(audio, "smoke.mp3", "audio/mpeg")

    bill = Path(__file__).parent / "sample_bill.png"
    checks = {
        "Bulbul v4 Flash + Saaras v4": speak_then_transcribe(),
        "Sarvam 105B": sarvam.chat(
            [{"role": "user", "content": f"Give one tiny first step for this chore: {LINE}"}]
        ),
        "Sarvam Vision": read_bill(bill.read_bytes(), bill.name, "image/png"),
        "Mayura": sarvam.mayura("Pay the electricity bill tomorrow.", "hi-IN"),
        "Sarvam Translate": sarvam.sarvam_translate(
            "Pay the electricity bill tomorrow.", "ta-IN", "en-IN"
        ),
    }
    failed = 0
    for name, check in checks.items():
        try:
            print(f"ok   {name}: {await check}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {e}")

    print()
    with Session(db.engine) as session:
        for row in session.exec(select(db.CallLog).where(db.CallLog.id > last_id)):
            print(f"{row.product:22} {row.ms:6} ms  ok={row.ok}  Rs {row.credits:.4f}")
    await sarvam.http.aclose()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
