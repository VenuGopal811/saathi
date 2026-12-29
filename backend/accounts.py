"""Accounts: email and password, or Google, or a guest who leaves nothing behind.

Each person also picks the language Saathi speaks.
"""

import logging
import os
import re
import secrets
import time
from hashlib import scrypt, sha256
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select

import db
import sarvam

LOGIN_SECONDS = 30 * 24 * 3600
GUEST_SECONDS = 3 * 3600
WRONG_TRIES = 10  # after these, one account takes no password for a while
LOCK_SECONDS = 15 * 60
TESTERS = [f"tester{n}@saathi.test" for n in range(1, 6)]  # nobody can own a .test address

log = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/account")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)


class GoogleAnswer(BaseModel):
    credential: str


class Token(BaseModel):
    token: str


class Choice(BaseModel):
    language: Literal[*sarvam.VOICES]


class Me(BaseModel):
    email: str
    guest: bool
    language: str | None


def login_key(authorization: Annotated[str, Header()] = "") -> str:
    return sha256(authorization.removeprefix("Bearer ").encode()).hexdigest()


def signed_in(key: Annotated[str, Depends(login_key)]) -> db.User:
    with Session(db.engine) as session:
        login = session.get(db.Login, key)
        if not login or login.until < time.time():
            raise HTTPException(401, "Please sign in.")
        return session.get(db.User, login.user_id)


User = Annotated[db.User, Depends(signed_in)]


def hashed(password: str, salt: bytes) -> str:
    return salt.hex() + scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()


def is_password(password: str, saved: str) -> bool:
    return secrets.compare_digest(hashed(password, bytes.fromhex(saved[:32])), saved)


def find(session: Session, email: str) -> db.User | None:
    return session.exec(select(db.User).where(db.User.email == email.strip().lower())).first()


def new_login(session: Session, user: db.User) -> Token:
    session.add(user)
    session.flush()  # gives a new user their id
    token = secrets.token_urlsafe(32)
    until = time.time() + (GUEST_SECONDS if user.guest else LOGIN_SECONDS)
    session.add(db.Login(key=login_key(token), user_id=user.id, until=until))
    session.commit()
    clean_up()
    return Token(token=token)


def clean_up() -> None:
    """Deletes the logins that have ended, and guests who left with all they had."""
    with Session(db.engine) as session:
        session.exec(delete(db.Login).where(col(db.Login.until) < time.time()))
        guest = col(db.User.email).startswith(db.GUEST)
        session.exec(delete(db.User).where(guest, col(db.User.id).not_in(select(db.Login.user_id))))
        owner = col(db.Task.owner)
        left = owner.startswith(db.GUEST), owner.not_in(select(db.User.email))
        for task in session.exec(select(db.Task).where(*left)):
            session.delete(task)
        session.commit()


def set_up_testers() -> None:
    """Accounts to hand to people who try Saathi. They all have the password in TEST_PASSWORD."""
    password = os.environ.get("TEST_PASSWORD")
    if not password:
        return
    if len(password) < 8:  # the sign-in page takes no shorter one
        log.warning("TEST_PASSWORD is shorter than 8 characters, so there are no tester accounts.")
        return
    with Session(db.engine) as session:
        for email in TESTERS:
            user = find(session, email) or db.User(email=email)
            if user.password and is_password(password, user.password):
                continue
            user.password = hashed(password, secrets.token_bytes(16))
            session.add(user)
            session.exec(delete(db.Login).where(db.Login.user_id == user.id))
        session.commit()


@router.post("/guest")
def guest() -> Token:
    with Session(db.engine) as session:
        return new_login(session, db.User(email=db.GUEST + secrets.token_hex(16)))


# shortcut: nobody proves the email is theirs and there is no reset, add both once Saathi can email
@router.post("/signup")
def sign_up(body: Credentials) -> Token:
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "Please check the email address.")
    user = db.User(email=email, password=hashed(body.password, secrets.token_bytes(16)))
    with Session(db.engine) as session:
        try:
            return new_login(session, user)
        except IntegrityError as e:
            raise HTTPException(409, "This email has an account already. Sign in instead.") from e


@router.post("/login")
def log_in(body: Credentials) -> Token:
    with Session(db.engine) as session:
        user = find(session, body.email)
        recent = user and time.time() - user.wrong_at < LOCK_SECONDS
        if recent and user.wrong_tries >= WRONG_TRIES:
            raise HTTPException(429, "Too many wrong tries. Please try again in 15 minutes.")
        if user and not user.password:
            raise HTTPException(401, "This account signs in with Google.")
        if not user or not is_password(body.password, user.password):
            if user:
                user.wrong_tries = db.User.wrong_tries + 1 if recent else 1
                user.wrong_at = time.time()
                session.commit()
            raise HTTPException(401, "No account has that email and password. New here? Sign up.")
        user.wrong_tries = 0
        return new_login(session, user)


@router.get("/google")
def google_client() -> dict[str, str | None]:
    """The page shows Google's button only when there is an id."""
    return {"client_id": os.environ.get("GOOGLE_CLIENT_ID")}


@router.post("/google")
def google(body: GoogleAnswer) -> Token:
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    if not client_id:  # without an id, Google's check would accept a token made for any app
        raise HTTPException(404, "Google sign-in is not set up yet.")
    try:
        person = id_token.verify_oauth2_token(
            body.credential, Request(), client_id, clock_skew_in_seconds=10
        )
    except (ValueError, GoogleAuthError) as e:
        raise HTTPException(401, "Google could not confirm it is you. Please try again.") from e
    with Session(db.engine) as session:
        known = select(db.User).where(db.User.google_id == person["sub"])
        if user := session.exec(known).first():
            return new_login(session, user)
        email = person["email"].lower()
        user = find(session, email) or db.User(email=email)
        if user.id:
            # Google can speak only for the addresses it runs: Gmail and Workspace ones.
            runs_it = email.endswith("@gmail.com") or person.get("hd")
            if not (runs_it and person.get("email_verified")):
                raise HTTPException(409, "This email has an account already. Use its password.")
            # Anyone could have signed up with this address, and Google just showed whose it is.
            user.password = None
            session.exec(delete(db.Login).where(db.Login.user_id == user.id))
        user.google_id = person["sub"]
        return new_login(session, user)


@router.post("/logout", status_code=204)
def log_out(key: Annotated[str, Depends(login_key)]) -> None:
    with Session(db.engine) as session:
        session.exec(delete(db.Login).where(db.Login.key == key))
        session.commit()
    clean_up()


@router.get("")
def me(user: User) -> Me:
    return user


@router.patch("")
def choose_language(user: User, body: Choice) -> Me:
    with Session(db.engine, expire_on_commit=False) as session:
        session.add(user)
        user.language = body.language
        session.commit()
        return user
