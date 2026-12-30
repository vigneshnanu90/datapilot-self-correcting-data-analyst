"""Runs: storage, state changes, background work and clean-up."""
import asyncio
import hashlib
import logging
import shutil
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError

from app.ai import workflow
from app.ai.budget import Ledger
from app.ai.sandbox import SandboxUnavailable
from app.ai.team import Team
from app.models import AgentMessage, Artifact, Dataset, Run, RunEvent, Session
from app.services import intake
from app.services.errors import ApiError

log = logging.getLogger("datapilot")
ACTIVE = ("queued", "running")
RETENTION = timedelta(days=7)
PARALLEL, WAITING = 2, 10
QUEUE_LOCK = 7_240_332


def now():
    return datetime.now(timezone.utc)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Recorder:
    """Writes one run. Each message, its event and the counter are one transaction."""

    def __init__(self, service, run_id, session_id, filename):
        self.service, self.run_id, self.session_id, self.filename = service, run_id, session_id, filename
        self.prepared = None

    def _event(self, db, event):
        seq = (db.scalar(select(func.max(RunEvent.seq)).where(RunEvent.run_id == self.run_id)) or 0) + 1
        db.add(RunEvent(run_id=self.run_id, seq=seq, type=event["type"], payload=event))

    def _run(self, db):
        run = db.scalar(select(Run).where(Run.id == self.run_id).with_for_update())
        if run is None or run.status != "running":
            raise RuntimeError("The run is not active.")
        return run

    def event(self, event):
        with self.service.sessions.begin() as db:
            self._run(db)
            self._event(db, event)

    def prepare(self, text_parts, charts, source, spec):
        """Write the files first. They become visible only with the approval transaction."""
        folder = self.service.folder(self.session_id) / str(self.run_id)
        folder.mkdir(parents=True, exist_ok=True)
        items = [(name, title, "chart", data) for name, title, data in charts] + [("analysis.py", "analysis.py", "script", source.encode())]
        saved = []
        for name, title, kind, data in items:
            path = folder / f"{uuid.uuid4().hex}.bin"
            path.write_bytes(data)
            saved.append(Artifact(run_id=self.run_id, name=name, title=title, kind=kind, sha256=digest(data), size_bytes=len(data),
                                  storage_key=path.relative_to(self.service.data_dir).as_posix()))
        self.prepared = text_parts, saved, spec

    def message(self, seq, role, kind, attempt, summary, content, event):
        with self.service.sessions.begin() as db:
            run = self._run(db)
            db.add(AgentMessage(run_id=self.run_id, seq=seq, role=role, kind=kind, attempt=attempt, summary=summary, content=content))
            run.message_count = seq
            if kind == "approved":
                (headline, answer, question), artifacts, spec = self.prepared
                run.status, run.finished_at, run.spec = "approved", now(), spec
                run.headline, run.answer, run.suggested_question = headline[:300], answer, question[:500]
                db.add_all(artifacts)
                db.flush()
                event = {"type": "approved", "from": "reviewer", "to": "reviewer", "message": summary, "attempt": attempt}
            if event:
                self._event(db, event)
        log.info("run %s: message %d %s %s", self.run_id, seq, role, kind)

    def fail(self, code, message):
        self.service.fail(self.run_id, code, message)


class RunService:
    def __init__(self, sessions, data_dir, sandbox, model_plan):
        self.sessions, self.data_dir, self.sandbox, self.model_plan = sessions, data_dir.resolve(), sandbox, model_plan
        self.tasks: dict[uuid.UUID, asyncio.Task] = {}
        self.slots = asyncio.Semaphore(PARALLEL)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    # Sessions

    def folder(self, session_id):
        return self.data_dir / str(session_id)

    def session(self, token):
        if not token or len(token) > 200:
            return None
        with self.sessions.begin() as db:
            return db.scalar(update(Session).where(Session.token_hash == digest(token.encode()), Session.expires_at > now())
                             .values(last_seen_at=now()).returning(Session.id))

    def new_session(self, token):
        with self.sessions.begin() as db:
            item = Session(token_hash=digest(token.encode()), expires_at=now() + RETENTION)
            db.add(item)
            db.flush()
            return item.id

    async def delete_session(self, session_id):
        with self.sessions() as db:
            ids = db.scalars(select(Run.id).where(Run.session_id == session_id)).all()
        running = [self.tasks[i] for i in ids if i in self.tasks]
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        await asyncio.to_thread(self._delete_session, session_id)

    def _delete_session(self, session_id):
        with self.sessions.begin() as db:
            db.execute(delete(Session).where(Session.id == session_id))
        shutil.rmtree(self.folder(session_id), ignore_errors=True)

    # Runs

    def ready(self):
        """Refuse before anything is stored if the run cannot work."""
        if self.model_plan is None:
            raise ApiError(503, "model_disabled", "Live analysis is switched off on this server. You can still watch the sample.")
        try:
            self.sandbox.check()
        except SandboxUnavailable:
            raise ApiError(503, "sandbox_unavailable", "The Docker sandbox is not available. Start Docker Desktop and build the sandbox image.") from None

    def existing(self, session_id, client_key):
        with self.sessions() as db:
            return db.scalar(select(Run.id).where(Run.session_id == session_id, Run.client_key == client_key))

    def create(self, session_id, client_key, question, filename, data, profile):
        key = f"{session_id}/{uuid.uuid4().hex}.csv"
        path = self.data_dir / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        dataset = Dataset(id=uuid.uuid4(), session_id=session_id, original_name=filename, sha256=digest(data), size_bytes=len(data),
                          row_count=profile["rows"], column_profile=profile, storage_key=key)
        try:
            run_id, created = self._insert(session_id, client_key, question, dataset.id, dataset=dataset)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        if not created:
            path.unlink(missing_ok=True)
        return run_id, created

    def follow_up(self, session_id, parent_id, client_key, question):
        parent = self.owned(session_id, parent_id)
        if parent.status != "approved":
            raise ApiError(409, "conflict", "Only an approved analysis can have a follow-up.")
        return self._insert(session_id, client_key, question, parent.dataset_id, parent_id=parent_id)

    def _insert(self, session_id, client_key, question, dataset_id, dataset=None, parent_id=None):
        try:
            with self.sessions.begin() as db:
                db.execute(text("select pg_advisory_xact_lock(:n)"), {"n": QUEUE_LOCK})
                same = db.scalar(select(Run.id).where(Run.session_id == session_id, Run.client_key == client_key))
                if same:
                    return same, False
                if db.scalar(select(func.count()).select_from(Run).where(Run.status.in_(ACTIVE))) >= PARALLEL + WAITING:
                    raise ApiError(429, "busy", "The server is busy. Try again in a few minutes.")
                if dataset is not None:
                    db.add(dataset)
                    db.flush()
                run = Run(session_id=session_id, dataset_id=dataset_id, parent_run_id=parent_id, client_key=client_key, question=question)
                db.add(run)
                db.flush()
                return run.id, True
        except IntegrityError as error:
            if "uq_runs_active_session" in str(error.orig):
                raise ApiError(409, "conflict", "An analysis is already running in this browser.") from None
            raise

    def owned(self, session_id, run_id):
        with self.sessions() as db:
            run = db.scalar(select(Run).where(Run.id == run_id, Run.session_id == session_id)) if session_id else None
        if run is None:
            raise ApiError(404, "not_found", "This analysis was not found.")
        return run

    def newest(self, session_id):
        with self.sessions() as db:
            found = db.scalar(select(Run.id).where(Run.session_id == session_id).order_by(Run.created_at.desc()).limit(1)) if session_id else None
        if found is None:
            raise ApiError(404, "not_found", "This analysis was not found.")
        return found

    def accept(self, session_id, run_id):
        with self.sessions.begin() as db:
            run = db.scalar(select(Run).where(Run.id == run_id, Run.session_id == session_id).with_for_update()) if session_id else None
            if run is None:
                raise ApiError(404, "not_found", "This analysis was not found.")
            if run.status != "approved":
                raise ApiError(409, "conflict", "Only an approved analysis can be accepted.")
            run.accepted_at = run.accepted_at or now()

    def status(self, session_id, run_id):
        run = self.owned(session_id, run_id)
        with self.sessions() as db:
            name = db.scalar(select(Dataset.original_name).where(Dataset.id == run.dataset_id))
        return {"id": str(run.id), "status": run.status, "filename": name, "question": run.question, "message_count": run.message_count,
                "failure": {"code": run.failure_code, "message": run.failure_message} if run.failure_code else None,
                "report": self.report(run, name) if run.status == "approved" else None,
                "accepted_at": run.accepted_at.isoformat() if run.accepted_at else None,
                "parent_run_id": str(run.parent_run_id) if run.parent_run_id else None}

    def report(self, run, filename):
        base = f"/api/v1/runs/{run.id}/artifacts/"
        with self.sessions() as db:
            items = db.scalars(select(Artifact).where(Artifact.run_id == run.id)).all()
            messages = db.scalars(select(AgentMessage).where(AgentMessage.run_id == run.id).order_by(AgentMessage.seq)).all()
        # The table was built from the verified values when the run was approved.
        ranking = next((m.content.get("ranking") for m in messages if m.kind == "approved"), None)
        order = {"trend": 0, "ranking": 0}
        charts = sorted((a for a in items if a.kind == "chart"), key=lambda a: order.get(a.name[:-4].rsplit("_", 1)[-1], 1))
        return {"run_id": str(run.id), "filename": filename, "headline": run.headline, "answer": run.answer, "ranking": ranking,
                "charts": [{"title": a.title, "url": base + a.name} for a in charts],
                "script": next((base + a.name for a in items if a.kind == "script"), None),
                "events": [{"from": m.role, "message": m.summary} for m in messages],
                "suggested_question": run.suggested_question, "accepted_at": run.accepted_at.isoformat() if run.accepted_at else None}

    def events(self, session_id, run_id, after):
        run = self.owned(session_id, run_id)
        with self.sessions() as db:
            found = db.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after).order_by(RunEvent.seq)).all()
            name = db.scalar(select(Dataset.original_name).where(Dataset.id == run.dataset_id))
        # The status was read first, so a finished run always comes with its last event.
        result = [(e.seq, {**e.payload, "report": self.report(self.owned(session_id, run_id), name)} if e.type == "approved" else e.payload) for e in found]
        return result, run.status not in ACTIVE

    def artifact(self, session_id, run_id, name):
        self.owned(session_id, run_id)
        with self.sessions() as db:
            item = db.scalar(select(Artifact).where(Artifact.run_id == run_id, Artifact.name == name))
        path = (self.data_dir / item.storage_key).resolve() if item else None
        if not path or not path.is_relative_to(self.data_dir) or not path.is_file():
            raise ApiError(404, "not_found", "This file was not found.")
        data = path.read_bytes()
        if digest(data) != item.sha256:
            log.error("run %s: stored file does not match its hash", run_id)
            raise ApiError(404, "not_found", "This file was not found.")
        return item, data

    def fail(self, run_id, code, message):
        with self.sessions.begin() as db:
            run = db.scalar(select(Run).where(Run.id == run_id).with_for_update())
            if run is None or run.status not in ACTIVE:
                return
            last = db.scalar(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq.desc()).limit(1))
            role = last.payload["to"] if last else "planner"
            seq = last.seq if last else 0
            if not last:
                seq = 1
                db.add(RunEvent(run_id=run_id, seq=1, type="start", payload={"type": "start", "from": "planner", "to": "planner", "message": "Reading the question and the columns.", "attempt": 1}))
            run.status, run.failure_code, run.failure_message, run.finished_at = "failed", code, message[:600], now()
            db.add(RunEvent(run_id=run_id, seq=seq + 1, type="failed", payload={"type": "failed", "from": role, "to": role, "message": message[:600], "attempt": 1}))
        log.info("run %s: failed %s", run_id, code)

    # Background work

    def start(self, run_id):
        task = asyncio.create_task(self._work(run_id))
        self.tasks[run_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(run_id, None))

    async def _work(self, run_id):
        try:
            async with self.slots:
                job = await asyncio.to_thread(self._job, run_id)
                if job:
                    await workflow.run(job)
        except asyncio.CancelledError:
            await asyncio.shield(asyncio.to_thread(self.fail, run_id, "interrupted", "The analysis was stopped."))
            raise
        except Exception as error:
            log.error("run %s: %s", run_id, type(error).__name__)
            await asyncio.to_thread(self.fail, run_id, "internal_error", "The analysis stopped because of an internal error.")

    def _job(self, run_id):
        with self.sessions.begin() as db:
            run = db.scalar(select(Run).where(Run.id == run_id).with_for_update())
            if run is None or run.status != "queued":
                return None
            run.status, run.started_at = "running", now()
            dataset = db.get(Dataset, run.dataset_id)
            old = db.get(Run, run.parent_run_id) if run.parent_run_id else None
            parent = {"question": old.question, "spec": old.spec, "headline": old.headline, "specs": []} if old else None
            while old:
                parent["specs"].append(old.spec)
                old = db.get(Run, old.parent_run_id) if old.parent_run_id else None
        path = self.data_dir / dataset.storage_key
        data = path.read_bytes()
        if digest(data) != dataset.sha256:
            raise RuntimeError("The stored CSV changed.")
        p = self.model_plan
        team = Team(p, Ledger(self.sessions, p.name, p.price_input, p.price_output), run_id)
        return workflow.Job(question=run.question, profile=intake.with_scales(data, dataset.column_profile), data=data, csv_path=path, team=team, sandbox=self.sandbox,
                            recorder=Recorder(self, run_id, run.session_id, dataset.original_name), parent=parent)

    async def stop(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # Upkeep

    def recover(self):
        """After a restart nothing is repeated, because that could cost money twice."""
        with self.sessions() as db:
            ids = db.scalars(select(Run.id).where(Run.status.in_(ACTIVE))).all()
        for run_id in ids:
            self.fail(run_id, "interrupted", "The server was restarted during the analysis. Start it again.")
        return len(ids)

    def clean(self):
        """Delete expired sessions, and files without a database record."""
        with self.sessions() as db:
            expired = db.scalars(select(Session.id).where(Session.expires_at <= now())).all()
        for session_id in expired:
            self._delete_session(session_id)
        with self.sessions() as db:
            known = {str(i) for i in db.scalars(select(Session.id))}
        for folder in self.data_dir.iterdir():
            try:
                uuid.UUID(folder.name)
            except ValueError:
                continue
            if folder.is_dir() and folder.name not in known and folder.stat().st_mtime < now().timestamp() - 3600:
                shutil.rmtree(folder, ignore_errors=True)
        return len(expired)
