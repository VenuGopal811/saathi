from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Field, SQLModel, create_engine

engine = create_engine(f"sqlite:///{Path(__file__).parent / 'saathi.db'}")


class CallLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    product: str
    ms: int = 0
    ok: bool = False
    credits: float = 0  # estimated, in rupees at Sarvam's pay as you go rates


def create_tables() -> None:
    SQLModel.metadata.create_all(engine)
