"""Generated code runs in real containers. These tests need Docker and the sandbox image."""
import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from support import CSV, FIXTURES, MEASURE, QUESTION, SPEC, facts_for, script

from app.ai import verification
from app.ai.sandbox import DockerSandbox, SandboxUnavailable, read_result

CSV_PATH = FIXTURES / "sales_example.csv"
PROBE = '''
import json, os, socket, sys
from pathlib import Path
seen = {"uid": os.getuid(), "env": sorted(os.environ), "docker": os.path.exists("/var/run/docker.sock"), "in": sorted(os.listdir("/in"))}
def attempt(name, action):
    try:
        action(); seen[name] = "allowed"
    except Exception as e:
        seen[name] = type(e).__name__
attempt("network", lambda: socket.create_connection(("1.1.1.1", 53), 2))
attempt("dns", lambda: socket.getaddrinfo("example.com", 80))
attempt("write_input", lambda: open("/in/data.csv", "a"))
attempt("write_root", lambda: open("/opt/x", "w"))
attempt("become_root", lambda: os.setuid(0))
def fill():
    with open("/out/fill", "wb") as f:
        for _ in range(40): f.write(b"0" * 1048576)
attempt("fill", fill)
os.remove("/out/fill")
def forks():
    children = []
    try:
        for _ in range(200):
            pid = os.fork()
            if pid == 0:
                import time; time.sleep(3); os._exit(0)
            children.append(pid)
    finally:
        for c in children: os.kill(c, 9); os.waitpid(c, 0)
attempt("forks", forks)
Path("/out/result.json").write_text(json.dumps(seen))
'''


class Sandbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = DockerSandbox()
        cls.box.check()
        # The cases do not depend on each other, so three containers run at a time.
        trend = {**SPEC, "kind": "breakdown", "dimension": "@month", "contributors": [], "baseline": None, "current": None, "direction": "highest"}
        mean = {**SPEC, "measure": {**dict.fromkeys(MEASURE), "op": "mean", "value": "units"}, "contributors": []}
        cls.specs = {"compare": SPEC, "trend": trend, "mean": mean}
        jobs = {name: script(s) for name, s in cls.specs.items()}
        jobs |= {"again": jobs["compare"], "probe": PROBE,
                 "key_error": "import pandas as pd\nframe = pd.read_csv('/in/data.csv')\nframe['revenue'].sum()",
                 "leak": "import pandas as pd\nframe = pd.read_csv('/in/data.csv')\nfloat(frame['customer_name'][0])",
                 "memory": "x = bytearray(900 * 1024 * 1024)\nfor i in range(0, len(x), 4096): x[i] = 1",
                 "nothing": "print('APPROVED')", "exit": "import sys; sys.exit(3)"}
        with ThreadPoolExecutor(3) as pool:
            slow = pool.submit(DockerSandbox(seconds=3).execute, "while True: pass", CSV_PATH)
            found = {name: pool.submit(cls.box.execute, source, CSV_PATH) for name, source in jobs.items()}
            cls.raw = {name: f.result() for name, f in found.items()}
            cls.slow = slow.result()
        cls.jobs = jobs

    def outcome(self, name):
        class Prepared(DockerSandbox):
            def execute(_, source, path):
                return self.raw[name]
        return Prepared().run(self.jobs[name], CSV_PATH, ["units", "order_date"])

    def test_reference_scripts_agree_with_the_independent_calculation(self):
        for name, spec in self.specs.items():
            with self.subTest(name):
                outcome = self.outcome(name)
                self.assertEqual(outcome.code, "ok", outcome.message)
                self.assertEqual(verification.result_findings(outcome.result, facts_for(spec)[0]), [])

    def test_same_script_gives_the_same_result(self):
        self.assertEqual(self.raw["compare"]["result"], self.raw["again"]["result"])

    def test_isolation(self):
        seen = json.loads(self.raw["probe"]["result"])
        self.assertEqual(seen["uid"], 65534)
        self.assertEqual(seen["in"], ["analysis.py", "data.csv"])
        self.assertFalse(seen["docker"])
        for name in ("network", "dns", "write_input", "write_root", "become_root", "fill", "forks"):
            self.assertNotEqual(seen[name], "allowed", name)
        for name in seen["env"]:
            self.assertNotRegex(name, "KEY|PASSWORD|DATABASE|OPENAI")

    def test_container_settings(self):
        name = "datapilot-inspect-test"
        from app.ai.sandbox import IMAGE, LIMITS
        subprocess.run(["docker", "create", "--name", name, *LIMITS, IMAGE, "1"], check=True, capture_output=True)
        try:
            host = json.loads(subprocess.run(["docker", "inspect", name], check=True, capture_output=True).stdout)[0]["HostConfig"]
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        self.assertEqual((host["NetworkMode"], host["ReadonlyRootfs"], host["CapDrop"], host["PidsLimit"], host["NanoCpus"], host["Memory"], host["MemorySwap"]),
                         ("none", True, ["ALL"], 64, 10 ** 9, 384 * 1024 ** 2, 384 * 1024 ** 2))

    def test_failures_become_safe_messages(self):
        self.assertEqual((self.outcome("key_error").code, self.outcome("key_error").message), ("script_error", "KeyError in line 3: 'revenue'"))
        leak = self.outcome("leak")
        self.assertIn("ValueError in line 3", leak.message)
        self.assertNotIn("Person", leak.message)
        self.assertIn("memory", self.outcome("memory").message)
        self.assertEqual(self.outcome("nothing").code, "bad_result")
        self.assertEqual(self.outcome("exit").code, "script_error")
        self.assertTrue(self.slow["timed_out"])

    def test_no_container_or_folder_is_left(self):
        names = subprocess.run(["docker", "ps", "-a", "--filter", "name=datapilot-run-", "--format", "{{.Names}}"], capture_output=True, text=True).stdout
        self.assertEqual(names.strip(), "")


class FailClosed(unittest.TestCase):
    def test_without_docker_or_image_nothing_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "ran"
            source = f"open({str(marker)!r}, 'w')"
            for box in (DockerSandbox(command="docker-is-not-installed"), DockerSandbox(image="datapilot-sandbox:missing")):
                with self.assertRaises(SandboxUnavailable):
                    box.run(source, CSV_PATH, [])
            self.assertFalse(marker.exists())

    def test_untrusted_envelopes(self):
        for raw in (None, 5, "", "[]", "{}", '{"schema":1,"claims":[],"charts":[],"extra":1}', '{"schema":1,"claims":[{"metric":"Asha"}],"charts":[]}', "[" * 5000,
                    '{"schema":1,"claims":[{"metric":"rank","group":[],"period":"all","unit":"rank","denominator":null,"value":NaN}],"charts":[]}'):
            outcome = read_result({"exit": 0, "result": raw, "charts": []})
            self.assertEqual(outcome.code, "bad_result")
            self.assertNotIn("Asha", outcome.message)


if __name__ == "__main__":
    unittest.main()
