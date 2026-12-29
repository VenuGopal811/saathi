import os
from datetime import UTC, date, datetime
from pathlib import Path

from sqlmodel import JSON, Field, Relationship, Session, SQLModel, col, create_engine, select

# Online, Railway names the disk that survives restarts. Elsewhere the file sits next to the code.
folder = Path(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH", Path(__file__).parent))
engine = create_engine(f"sqlite:///{folder / 'saathi.db'}")

GUEST = "guest "  # no email address can start like this


class CallLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    product: str
    ms: int = 0
    ok: bool = False
    credits: float = 0  # estimated, in rupees at Sarvam's pay as you go rates


class Cache(SQLModel, table=True):
    key: str = Field(primary_key=True)  # product and file SHA-256
    value: str


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True)  # in lower case, or "guest " and random letters for a guest
    password: str | None = None  # salt and scrypt hash, or nothing for someone who uses Google
    google_id: str | None = Field(default=None, unique=True)
    language: str | None = None  # what Saathi speaks with them, once they have picked it
    wrong_tries: int = 0
    wrong_at: float = 0

    @property
    def guest(self) -> bool:
        return self.email.startswith(GUEST)


class Login(SQLModel, table=True):
    key: str = Field(primary_key=True)  # SHA-256 of the token, so a stolen database opens nothing
    user_id: int = Field(foreign_key="user.id")
    until: float


class TaskFields(SQLModel):
    title: str
    title_lang: str
    due_date: date | None = None
    category: str = "other"
    status: str = "pending"
    source: str = "voice"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Task(TaskFields, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner: str = Field(index=True)  # the user's id, or a guest's name, as ids are used again
    steps: list["Step"] = Relationship(
        cascade_delete=True, sa_relationship_kwargs={"order_by": "Step.order"}
    )
    doc: "DocFields" = Relationship(
        cascade_delete=True, sa_relationship_kwargs={"uselist": False}
    )
    draft: "Draft" = Relationship(
        cascade_delete=True, sa_relationship_kwargs={"uselist": False}
    )
    lookup: "Lookup" = Relationship(
        cascade_delete=True, sa_relationship_kwargs={"uselist": False}
    )


class Step(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id")
    order: int
    text: str
    action: str = "none"
    done: bool = False


class DocFields(SQLModel, table=True):
    task_id: int = Field(foreign_key="task.id", primary_key=True)
    biller: str | None = None
    amount: float | None = None
    due_date: date | None = None
    account_no: str | None = None
    confidence: dict[str, float] = Field(sa_type=JSON)  # 0 to 1 for each field


class Draft(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id")
    kind: str
    lang: str
    script: str = "native"
    # What Sarvam 105B wrote, kept so the draft can be redone in another script. A chat message has
    # two lines above it with what the user calls the person: "दादी" and "Dadi".
    text_en: str
    body: str


class Lookup(SQLModel, table=True):
    """The websites a task needs."""

    task_id: int = Field(foreign_key="task.id", primary_key=True)
    need: str  # a few English words, all that OpenRouter is told
    question: str | None = None  # "Which bank is it?" until that is known
    # None until looked up. While there is a question, the ones to choose from.
    sites: list[dict[str, str]] | None = Field(default=None, sa_type=JSON)


class TaskOut(TaskFields):
    id: int
    steps: list[Step]
    doc: DocFields | None
    draft: Draft | None
    lookup: Lookup | None


def tasks_of(owner: str) -> list[TaskOut]:
    """The pending ones first, and of those, the ones due soonest."""
    mine = select(Task).where(Task.owner == owner)
    order = col(Task.status).desc(), col(Task.due_date).asc().nulls_last(), col(Task.id).desc()
    with Session(engine) as session:
        return [TaskOut.model_validate(task) for task in session.exec(mine.order_by(*order))]


def create_tables() -> None:
    SQLModel.metadata.create_all(engine)
