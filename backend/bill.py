"""Reads a bill photo with Sarvam Vision."""

from datetime import date

from pydantic import BaseModel, ValidationError, field_validator

import sarvam
from dates import resolve_due, today

SCHEMA = {
    "type": "object",
    "properties": {
        "biller": {"type": "string", "description": "Company or office that issued the bill"},
        "amount": {"type": "number", "description": "Total amount to pay now, in rupees"},
        "due_date": {"type": "string", "description": "Last date to pay, as YYYY-MM-DD"},
        "account_no": {
            "type": "string",
            "description": "Consumer, customer or account number, exactly as printed",
        },
    },
}


class Bill(BaseModel):
    biller: str | None = None
    amount: float | None = None
    due_date: date | None = None
    account_no: str | None = None

    @field_validator("biller", "account_no", mode="before")
    @classmethod
    def tidy(cls, value):
        return str(value).strip() or None if value is not None else None

    @field_validator("amount", mode="before")
    @classmethod
    def plain_number(cls, value):
        return value.replace(",", "") or None if isinstance(value, str) else value

    @field_validator("due_date", mode="before")
    @classmethod
    def real_date(cls, value):
        return resolve_due(value, today()) if isinstance(value, str) else None

    def in_words(self) -> str:
        """A short English line, ready to translate."""
        parts = [f"{self.biller} bill" if self.biller else "bill"]
        if self.amount is not None:
            parts.append(f"{self.amount:g} rupees")
        if self.due_date:
            parts.append(f"due on {self.due_date.day} {self.due_date:%B %Y}")
        return ", ".join(parts)


async def read_bill(
    photo: bytes, filename: str, content_type: str, keep: bool = True
) -> tuple[Bill, dict]:
    found = await sarvam.read_fields(photo, filename, content_type, SCHEMA, keep)
    try:
        return Bill(**found["fields"]), found["confidence"]
    except ValidationError as e:
        raise sarvam.SarvamError("Sarvam Vision sent fields Saathi could not use.") from e
