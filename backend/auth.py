"""Demo accounts at the edge only. Separate, revocable portal sessions."""

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import (
    JSON,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    select,
)

roles = {
    v.lower(): v
    for v in (
        "Candidate",
        "Recruiter",
        "Manager",
        "HR",
        "Interviewer",
        "Admin",
        "Support",
    )
}
router = APIRouter(prefix="/api/{portal}")
TTL = 8 * 3600
engine = create_engine(
    os.getenv("SESSION_URL", "sqlite:///sessions.db"), pool_pre_ping=True
)
meta = MetaData()
sessions = Table(
    "sessions",
    meta,
    Column("token", String, primary_key=True),
    Column("portal", String),
    Column("identity", JSON),
    Column("expires", Integer),
)
attempts = Table("attempts", meta, Column("portal", String), Column("at", Integer))
credentials = {}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def setup():
    if os.getenv("APP_ENV", "local") != "local":
        raise RuntimeError("Demo identity is local only")
    meta.create_all(engine)
    credentials.clear()
    for slug, data in json.loads(
        Path(os.getenv("CAREERS_ACCOUNTS", ".local-accounts.json")).read_text()
    ).items():
        portal = data.get("portal", slug)
        person = dict(
            sub=data.get("id", "user-" + slug),
            role=roles[portal],
            team=data.get("team", "team-1"),
        )
        credentials[portal, data["email"].lower()] = (digest(data["password"]), person)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)


def key(portal):
    return "careers_" + portal


def old(request, portal):
    return digest(request.cookies.get(key(portal), ""))


@router.post("/login")
def login(portal: str, form: Login, request: Request, response: Response):
    if portal not in roles:
        raise HTTPException(404, "Unknown portal")
    now = int(time.time())
    with engine.begin() as db:
        db.execute(attempts.delete().where(attempts.c.at <= now - 60))
        db.execute(sessions.delete().where(sessions.c.expires <= now))
        if (
            len(
                db.execute(
                    select(attempts).where(attempts.c.portal == portal).limit(10)
                ).all()
            )
            >= 10
        ):
            raise HTTPException(429, "Too many attempts. Try again in a minute.")
        expected, person = credentials.get(
            (portal, form.email.lower().strip()), ("", None)
        )
        valid = hmac.compare_digest(digest(form.password), expected)
        if not valid:
            db.execute(attempts.insert().values(portal=portal, at=now))
        else:
            db.execute(
                delete(sessions).where(
                    sessions.c.token == old(request, portal),
                    sessions.c.portal == portal,
                )
            )
            token = secrets.token_urlsafe(32)
            db.execute(
                sessions.insert().values(
                    token=digest(token),
                    portal=portal,
                    identity=person,
                    expires=now + TTL,
                )
            )
    if not valid:
        raise HTTPException(401, "Email or password is incorrect for this portal.")
    response.set_cookie(
        key(portal),
        token,
        max_age=TTL,
        path="/api/" + portal,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return {"role": roles[portal]}


@router.post("/logout")
def logout(portal: str, request: Request, response: Response):
    if portal not in roles:
        raise HTTPException(404, "Unknown portal")
    with engine.begin() as db:
        db.execute(
            delete(sessions).where(
                sessions.c.token == old(request, portal), sessions.c.portal == portal
            )
        )
    response.delete_cookie(key(portal), path="/api/" + portal)
    return {"signedOut": True}


def current(request: Request):
    portal = request.path_params["portal"]
    with engine.connect() as db:
        identity = db.scalar(
            select(sessions.c.identity).where(
                sessions.c.token == old(request, portal),
                sessions.c.portal == portal,
                sessions.c.expires > int(time.time()),
            )
        )
    if not identity:
        raise HTTPException(401, "Sign in to this portal to continue.")
    return identity
