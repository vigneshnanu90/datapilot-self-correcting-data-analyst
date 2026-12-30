"""HTTP interface of the analysis."""
import asyncio
import json
import unicodedata
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from app import auth
from app.services import intake
from app.services.errors import ApiError

router = APIRouter(prefix="/api")
write = [Depends(auth.same_origin)]
QUIET_SECONDS, POLL_SECONDS = 15, 0.25


class Failure(BaseModel):
    code: str
    message: str


class ChartLink(BaseModel):
    title: str
    url: str


class Ranking(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[str]]


class Report(BaseModel):
    run_id: uuid.UUID
    filename: str
    headline: str
    answer: str
    ranking: Ranking | None = None
    charts: list[ChartLink]
    script: str
    events: list[dict[str, str]]
    suggested_question: str | None
    accepted_at: str | None


class RunStatus(BaseModel):
    id: uuid.UUID
    status: str
    filename: str
    question: str
    message_count: int
    failure: Failure | None
    report: Report | None
    accepted_at: str | None
    parent_run_id: uuid.UUID | None


class FollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    client_key: uuid.UUID


def clean_question(value):
    text = " ".join("".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in value).split())
    if not 3 <= len(text) <= 500 or not any(c.isalpha() for c in text):
        raise ApiError(422, "invalid_question", "Ask a question with 3 to 500 characters.")
    return text


def clean_name(value):
    name = (value or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable() and unicodedata.category(c) != "Cf").strip()
    if not name.lower().endswith(".csv"):
        raise ApiError(422, "invalid_csv", "Choose a CSV file.")
    return name if len(name) <= 120 else name[:116] + ".csv"


@router.post("/v1/runs", status_code=202, response_model=RunStatus, dependencies=write)
async def create_run(request: Request, response: Response, file: Annotated[UploadFile, File()], question: Annotated[str, Form()],
                     client_key: Annotated[uuid.UUID, Form()]):
    runs = request.app.state.runs
    question, name = clean_question(question), clean_name(file.filename)
    known = await run_in_threadpool(auth.current, request)
    if known and (same := await run_in_threadpool(runs.existing, known, client_key)):
        return await run_in_threadpool(runs.status, known, same)
    await run_in_threadpool(runs.ready)
    data = await file.read(intake.MAX_BYTES + 1)
    if len(data) > intake.MAX_BYTES:
        raise ApiError(413, "too_large", "The file is larger than 10 MB.")
    try:
        profile = await run_in_threadpool(intake.describe, data)
    except intake.InvalidCsv as error:
        raise ApiError(422, "invalid_csv", str(error)) from None
    session_id = await run_in_threadpool(auth.begin, request, response)
    run_id, created = await run_in_threadpool(runs.create, session_id, client_key, question, name, data, profile)
    if created:
        runs.start(run_id)
    return await run_in_threadpool(runs.status, session_id, run_id)


@router.get("/v1/runs/{run_id}", response_model=RunStatus)
def get_run(run_id: uuid.UUID, request: Request):
    return request.app.state.runs.status(auth.current(request), run_id)


@router.post("/v1/runs/{run_id}/follow-ups", status_code=202, response_model=RunStatus, dependencies=write)
async def follow_up(run_id: uuid.UUID, body: FollowUp, request: Request):
    runs = request.app.state.runs
    session_id = await run_in_threadpool(auth.current, request)
    question = clean_question(body.question)
    await run_in_threadpool(runs.owned, session_id, run_id)
    await run_in_threadpool(runs.ready)
    new_id, created = await run_in_threadpool(runs.follow_up, session_id, run_id, body.client_key, question)
    if created:
        runs.start(new_id)
    return await run_in_threadpool(runs.status, session_id, new_id)


@router.post("/v1/runs/{run_id}/acceptance", response_model=RunStatus, dependencies=write)
def accept(run_id: uuid.UUID, request: Request):
    runs, session_id = request.app.state.runs, auth.current(request)
    runs.accept(session_id, run_id)
    return runs.status(session_id, run_id)


@router.get("/v1/runs/{run_id}/artifacts/{name}")
def artifact(run_id: uuid.UUID, name: str, request: Request):
    item, data = request.app.state.runs.artifact(auth.current(request), run_id, name)
    kind = "image/png" if item.kind == "chart" else "text/x-python; charset=utf-8"
    return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{item.name}"'})


@router.delete("/v1/session", status_code=204, dependencies=write)
async def delete_session(request: Request, response: Response):
    session_id = await run_in_threadpool(auth.current, request)
    if session_id:
        await request.app.state.runs.delete_session(session_id)
    response.delete_cookie(auth.COOKIE, path="/", secure=True, httponly=True, samesite="strict")


@router.get("/run/stream")
async def stream(request: Request, run: Annotated[uuid.UUID | None, Query()] = None, last_event_id: Annotated[str, Header()] = "0"):
    runs = request.app.state.runs
    session_id = await run_in_threadpool(auth.current, request)
    run_id = run or await run_in_threadpool(runs.newest, session_id)
    after = int(last_event_id) if last_event_id.isascii() and last_event_id.isdigit() and len(last_event_id) < 6 else 0
    events, finished = await run_in_threadpool(runs.events, session_id, run_id, after)
    if finished and not events:
        # 204 tells EventSource to stop reconnecting.
        return Response(status_code=204)

    async def send(events, finished, seq):
        quiet = 0.0
        while True:
            for seq, payload in events:
                yield f"id: {seq}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                quiet = 0.0
            if finished or request.app.state.closing.is_set() or await request.is_disconnected():
                return
            await asyncio.sleep(POLL_SECONDS)
            quiet += POLL_SECONDS
            if quiet >= QUIET_SECONDS:
                yield ": waiting\n\n"
                quiet = 0.0
            try:
                events, finished = await run_in_threadpool(runs.events, session_id, run_id, seq)
            except ApiError:
                return
    return StreamingResponse(send(events, finished, after), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
