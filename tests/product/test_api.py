"""HTTP behaviour with a real database and scripted model replies."""
import json
import os
import time
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from support import CSV, QUESTION, SPEC, DatabaseCase, FakeSandbox, Outcome, Script, plan_reply

from app import main
from app.models import Run, RunEvent, Session
from app.services import config, runs as run_module

ORIGIN = {"Origin": "https://testserver"}


class ApiCase(DatabaseCase):
    def client(self, script=None, sandbox=None, live=True):
        self.script = script or Script()
        settings = config.Settings(self.database.url, self.data_dir, ("testserver",), ())
        app = main.create_app(settings, sandbox or FakeSandbox(), self.script.plan if live else None, interface=Path("missing"))
        client = TestClient(app, base_url="https://testserver", headers=ORIGIN)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def send(self, client, question=QUESTION, data=CSV, name="sales.csv", key=None, **kw):
        return client.post("/api/v1/runs", files={"file": (name, data, "text/csv")}, data={"question": question, "client_key": key or str(uuid.uuid4())}, **kw)

    def finish(self, client, run_id):
        for _ in range(200):
            status = client.get(f"/api/v1/runs/{run_id}").json()
            if status["status"] in ("approved", "failed"):
                return status
            time.sleep(0.05)
        self.fail("The run did not finish.")

    def stream(self, client, run_id=None, after=None):
        response = client.get("/api/run/stream" + (f"?run={run_id}" if run_id else ""), headers={"Last-Event-ID": str(after)} if after is not None else {})
        blocks = [b for b in response.text.split("\n\n") if b.startswith("id:")]
        return response, [(int(b.split("\n")[0][4:]), json.loads(b.split("data: ", 1)[1])) for b in blocks]


class Journeys(ApiCase):
    def test_whole_journey(self):
        client = self.client()
        created = self.send(client, name="folder\\my sales.csv")
        self.assertEqual((created.status_code, created.json()["filename"]), (202, "my sales.csv"))
        cookie = created.headers["set-cookie"].lower()
        for part in ("httponly", "secure", "samesite=strict"):
            self.assertIn(part, cookie)
        run_id = created.json()["id"]
        status = self.finish(client, run_id)
        self.assertEqual(status["status"], "approved")
        response, events = self.stream(client, run_id)
        self.assertEqual([e["type"] for _, e in events], ["start", "handoff", "handoff", "handoff", "approved"])
        self.assertEqual(events[-1][1]["report"], status["report"])
        for item in [*(c["url"] for c in status["report"]["charts"]), status["report"]["script"]]:
            file = client.get(item)
            self.assertEqual(file.status_code, 200)
            self.assertIn("attachment", file.headers["content-disposition"])
            self.assertEqual((file.headers["x-content-type-options"], file.headers["cache-control"]), ("nosniff", "private, no-store"))
        accepted = client.post(f"/api/v1/runs/{run_id}/acceptance").json()["accepted_at"]
        self.assertEqual(client.post(f"/api/v1/runs/{run_id}/acceptance").json()["accepted_at"], accepted)
        follow = client.post(f"/api/v1/runs/{run_id}/follow-ups", json={"question": QUESTION, "client_key": str(uuid.uuid4())})
        self.assertEqual((follow.status_code, follow.json()["parent_run_id"], follow.json()["filename"]), (202, run_id, "my sales.csv"))
        self.assertEqual(self.finish(client, follow.json()["id"])["status"], "approved")
        self.assertIn("Electronics fell 32.67%", [t for r, t, _ in self.script.seen if r == "planner"][1])
        self.assertEqual(client.delete("/api/v1/session").status_code, 204)
        self.assertEqual(client.get(f"/api/v1/runs/{run_id}").status_code, 404)

    def test_reconnect_replay_and_restart_make_no_model_call(self):
        client = self.client()
        run_id = self.send(client).json()["id"]
        self.finish(client, run_id)
        calls = len(self.script.seen)
        self.assertEqual([s for s, _ in self.stream(client)[1]], [1, 2, 3, 4, 5])
        self.assertEqual([s for s, _ in self.stream(client, run_id, 3)[1]], [4, 5])
        self.assertEqual(self.stream(client, run_id, 5)[0].status_code, 204)
        cookies, first = client.cookies, self.script
        other = self.client()
        other.cookies = cookies
        self.assertEqual(len(self.stream(other, run_id)[1]), 5)
        self.assertEqual((len(first.seen), len(self.script.seen)), (calls, 0))

    def test_interrupted_run_fails_after_restart_and_is_not_repeated(self):
        client = self.client()
        run_id = self.send(client).json()["id"]
        self.finish(client, run_id)
        with client.app.state.sessions.begin() as db:
            db.execute(text("delete from run_events where run_id = :r and type = 'approved'"), {"r": run_id})
            db.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(status="running", finished_at=None))
        other = self.client()
        other.cookies = client.cookies
        status = other.get(f"/api/v1/runs/{run_id}").json()
        self.assertEqual((status["status"], status["failure"]["code"], status["report"]), ("failed", "interrupted", None))
        self.assertEqual(self.script.seen, [])
        self.assertEqual(self.stream(other, run_id)[1][-1][1]["type"], "failed")

    def test_failed_run_has_no_report_or_acceptance(self):
        client = self.client(sandbox=FakeSandbox(Outcome("script_error", "KeyError")))
        run_id = self.send(client).json()["id"]
        status = self.finish(client, run_id)
        self.assertEqual((status["status"], status["report"]), ("failed", None))
        event = self.stream(client, run_id)[1][-1][1]
        self.assertEqual((event["type"], "report" in event), ("failed", False))
        self.assertEqual(client.post(f"/api/v1/runs/{run_id}/acceptance").status_code, 409)
        self.assertEqual(client.post(f"/api/v1/runs/{run_id}/follow-ups", json={"question": QUESTION, "client_key": str(uuid.uuid4())}).status_code, 409)


class Limits(ApiCase):
    def test_other_sessions_get_404(self):
        client = self.client()
        status = self.finish(client, self.send(client).json()["id"])
        run_id, url = status["id"], status["report"]["script"]
        client.cookies.clear()
        for step in ("nobody", "somebody"):
            with self.subTest(step):
                for path in (f"/api/v1/runs/{run_id}", url, f"/api/run/stream?run={run_id}"):
                    self.assertEqual(client.get(path).status_code, 404)
                self.assertEqual(client.post(f"/api/v1/runs/{run_id}/acceptance").status_code, 404)
                self.assertEqual(client.post(f"/api/v1/runs/{run_id}/follow-ups", json={"question": QUESTION, "client_key": str(uuid.uuid4())}).status_code, 404)
            self.finish(client, self.send(client).json()["id"])

    def test_same_key_makes_one_run_and_one_active_run_per_session(self):
        client = self.client(Script(delay=0.4))
        key = str(uuid.uuid4())
        first = self.send(client, key=key)
        self.assertEqual(self.send(client, key=key).json()["id"], first.json()["id"])
        self.assertEqual(self.send(client).status_code, 409)
        self.finish(client, first.json()["id"])
        self.assertEqual(self.script.calls.count("planner"), 1)

    def test_queue_limit(self):
        client = self.client(Script(delay=0.4))
        with mock.patch.object(run_module, "PARALLEL", 1), mock.patch.object(run_module, "WAITING", 0):
            first = self.send(client)
            client_cookies = dict(client.cookies)
            client.cookies.clear()
            self.assertEqual(self.send(client).status_code, 429)
        client.cookies.clear()
        client.cookies.update(client_cookies)
        self.finish(client, first.json()["id"])

    def test_bad_requests(self):
        client = self.client()
        self.assertEqual(self.send(client, question=" a ").status_code, 422)
        self.assertEqual(self.send(client, question="x" * 501).status_code, 422)
        self.assertEqual(self.send(client, name="sales.xlsx").status_code, 422)
        bad = self.send(client, data=b"a,b\nx,y\n")
        self.assertEqual((bad.status_code, bad.json()["error"]["code"]), (422, "invalid_csv"))
        self.assertEqual(self.send(client, data=b"x" * (10 * 1024 * 1024 + 70_000)).status_code, 413)
        self.assertEqual(client.post("/api/v1/runs", content=iter([b"x"])).status_code, 411)
        self.assertEqual(client.post("/api/v1/runs", json={"question": "Asha"}).json()["error"]["code"], "bad_request")
        self.assertEqual(self.send(client, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(TestClient(client.app, base_url="https://testserver").delete("/api/v1/session").status_code, 403)
        self.assertEqual(client.get("/api/health", headers={"Host": "evil.example"}).status_code, 400)
        self.assertEqual(client.get("/api/nothing").status_code, 404)
        self.assertIsNone(client.cookies.get("dp_session"))
        self.assertEqual(self.script.seen, [])

    def test_disabled_model_and_missing_sandbox_store_nothing(self):
        for client, code in ((self.client(live=False), "model_disabled"), (self.client(sandbox=FakeSandbox(available=False)), "sandbox_unavailable")):
            response = self.send(client)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, code))
            self.assertIsNone(client.cookies.get("dp_session"))

    def test_changed_file_is_not_served(self):
        client = self.client()
        status = self.finish(client, self.send(client).json()["id"])
        for path in self.data_dir.rglob("*.bin"):
            path.write_bytes(b"changed")
        self.assertEqual(client.get(status["report"]["script"]).status_code, 404)

    def test_expired_sessions_are_deleted(self):
        client = self.client()
        run_id = self.finish(client, self.send(client).json()["id"])["id"]
        state = client.app.state
        with state.sessions.begin() as db:
            session = db.scalar(select(Run.session_id).where(Run.id == uuid.UUID(run_id)))
            db.execute(update(Session).where(Session.id == session).values(expires_at=run_module.now() - timedelta(minutes=1)))
        self.assertEqual(client.get(f"/api/v1/runs/{run_id}").status_code, 404)
        self.assertTrue(state.runs.folder(session).is_dir())
        self.assertGreaterEqual(state.runs.clean(), 1)
        self.assertFalse(state.runs.folder(session).exists())
        with state.sessions() as db:
            self.assertIsNone(db.get(Run, uuid.UUID(run_id)))

    def test_database_rules(self):
        client = self.client()
        run_id = uuid.UUID(self.finish(client, self.send(client).json()["id"])["id"])
        sessions = client.app.state.sessions
        stranger = client.app.state.runs.new_session("another")
        with sessions() as db:
            run = db.get(Run, run_id)
        for change in (lambda db: db.add(RunEvent(run_id=run_id, seq=99, type="failed", payload={})),
                       lambda db: db.add(Run(session_id=stranger, dataset_id=run.dataset_id, client_key=uuid.uuid4(), question="abc")),
                       lambda db: db.execute(update(Run).where(Run.id == run_id).values(message_count=13)),
                       lambda db: db.execute(update(Run).where(Run.id == run_id).values(status="failed"))):
            with self.assertRaises(IntegrityError), sessions.begin() as db:
                change(db)


class Settings(unittest.TestCase):
    def load(self, **env):
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://localhost/x", **env}, clear=True), mock.patch.object(config, "load_dotenv"), \
                mock.patch.object(Path, "home", return_value=Path("home")):
            return config.load()

    def test_local_database_address(self):
        with mock.patch.dict(os.environ, {"POSTGRES_PASSWORD": "p@/x"}, clear=True), mock.patch.object(config, "load_dotenv"):
            url = config.database_url()
        self.assertEqual((url.password, url.host, url.port, url.database), ("p@/x", "127.0.0.1", 55440, "datapilot"))
        self.assertNotIn("p@/x", repr(url))

    def test_paid_calls_need_every_setting(self):
        self.assertIsNone(self.load().live)
        self.assertIsNone(self.load(OPENAI_API_KEY="x", OPENAI_MODEL="m").live)
        full = {"MODEL_MODE": "live", "ALLOW_PAID_CALLS": "yes", "OPENAI_API_KEY": "k-9", "OPENAI_MODEL": "m", "PRICE_INPUT_PER_MILLION": "1", "PRICE_OUTPUT_PER_MILLION": "2"}
        self.assertNotIn("k-9", repr(self.load(**full)) + repr(self.load(**full).live))
        for name in full:
            if name != "MODEL_MODE":
                with self.assertRaises(ValueError):
                    self.load(**{**full, name: ""})
        with self.assertRaises(ValueError):
            self.load(**{**full, "PRICE_INPUT_PER_MILLION": "0"})


if __name__ == "__main__":
    unittest.main()
