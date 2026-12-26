import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .auth import current, engine, router, setup


@asynccontextmanager
async def lifespan(app):
    setup()
    async with httpx.AsyncClient(trust_env=False) as client:
        app.state.client = client
        yield
    engine.dispose()


app = FastAPI(title="Careers browser gateway", version="1.0.0", lifespan=lifespan)
app.include_router(router)


@app.middleware("http")
async def headers(request: Request, call_next):
    if request.method != "GET" and request.headers.get("x-careers") != "local":
        return Response(status_code=403)
    request.state.trace = uuid.uuid4().hex
    res = await call_next(request)
    res.headers["x-request-id"] = request.state.trace
    res.headers["Cache-Control"] = "no-store"
    return res


@app.get("/health")
def health():
    with engine.connect() as c:
        c.exec_driver_sql("SELECT 1")
    return {"service": "edge"}


class Action(BaseModel):
    action: str = Field(max_length=50)
    id: str = Field(default="", max_length=80)
    version: int | None = None
    fields: dict[str, str | int | bool] = {}


async def forward(
    request, service, path, person=None, *, body=None, media="application/json"
):
    headers = {"x-request-id": request.state.trace}
    if person:
        now = int(time.time())
        token = jwt.encode(
            dict(person, iss="careers-edge", aud=service, iat=now, exp=now + 45),
            os.environ[service.upper() + "_KEY"],
            algorithm="HS256",
        )
        headers["authorization"] = "Bearer " + token
    if body is not None:
        headers["content-type"] = media
        headers["idempotency-key"] = request.headers.get(
            "idempotency-key", request.state.trace
        )[:100]
    try:
        resp = await request.app.state.client.request(
            "GET" if body is None else "POST",
            os.environ[service.upper() + "_URL"] + path,
            headers=headers,
            content=body,
            timeout=16 if service == "assistant" else 5,
        )
    except httpx.RequestError:
        raise HTTPException(
            503, service.capitalize() + " is unavailable. Try again shortly."
        )
    if resp.status_code >= 500 or resp.status_code == 401:
        raise HTTPException(503, service.capitalize() + " temporarily unavailable.")
    return Response(
        resp.content,
        resp.status_code,
        headers={
            k: v
            for k, v in resp.headers.items()
            if k in ("content-type", "content-disposition")
        },
    )


@app.get("/api/public/jobs")
async def jobs(request: Request):
    return await forward(request, "hiring", "/v1/jobs")


@app.get("/api/{portal}/state")
async def state(portal: str, request: Request, person=Depends(current)):
    return await forward(request, "hiring", "/v1/" + portal + "/state", person)


@app.get("/api/{portal}/tickets")
async def tickets(portal: str, request: Request, person=Depends(current)):
    return await forward(request, "support", "/v1/tickets", person)


@app.post("/api/{portal}/action")
async def action(portal: str, request: Request, c: Action, person=Depends(current)):
    path = None
    if c.action == "submit":
        path = "/v1/applications"
        data = {**c.fields, "job_id": c.id}
    if c.action == "transition" and re.fullmatch("[A-Za-z0-9-]+", c.id):
        if c.fields.get("stage") == "Interview":
            path = f"/v1/interviews/{c.id}/book"
        if c.fields.get("stage") == "Offer":
            path = f"/v1/offers/{c.id}/issue"
        data = {**c.fields, "version": c.version}
    if path:
        return await forward(
            request, "hiring", path, person, body=json.dumps(data).encode()
        )
    if c.action in ("ticket", "resolve"):
        if c.action == "ticket":
            path = "/v1/tickets"
            data = {"subject": c.fields.get("subject"), "body": c.fields.get("body")}
        else:
            if not re.fullmatch("[A-Za-z0-9-]+", c.id):
                raise HTTPException(422, "Invalid ticket")
            path = f"/v1/tickets/{c.id}/replies"
            data = {"reply": c.fields.get("reply"), "version": c.version}

        return await forward(
            request, "support", path, person, body=json.dumps(data).encode()
        )
    return await forward(
        request,
        "hiring",
        "/v1/" + portal + "/action",
        person,
        body=c.model_dump_json().encode(),
    )


@app.post("/api/{portal}/assist")
async def assist(portal: str, request: Request, c: Action, person=Depends(current)):
    return await forward(
        request, "assistant", "/v1/assist", person, body=c.model_dump_json().encode()
    )


@app.post("/api/{portal}/imports")
async def imports(portal: str, request: Request, c: Action, person=Depends(current)):
    return await forward(
        request,
        "hiring",
        "/v1/" + portal + "/imports",
        person,
        body=c.model_dump_json().encode(),
    )


@app.post("/api/{portal}/extract")
async def extract(portal: str, request: Request, person=Depends(current)):
    if portal != "candidate":
        raise HTTPException(403)
    body = await request.body()
    if len(body) > 2100000:
        raise HTTPException(413, "Maximum file size is 2 MB")
    return await forward(
        request,
        "hiring",
        "/v1/candidate/extract",
        person,
        body=body,
        media=request.headers.get("content-type", ""),
    )


@app.get("/api/{portal}/calendar/{ref}")
async def calendar(portal: str, ref: str, request: Request, person=Depends(current)):
    import re

    if not re.fullmatch("[A-Za-z0-9-]+", ref):
        raise HTTPException(422)
    return await forward(
        request, "hiring", "/v1/" + portal + "/calendar/" + ref, person
    )
