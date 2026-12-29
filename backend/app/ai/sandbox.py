"""Run generated code in a disposable container. There is no other way to run it."""
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.ai.contracts import ScriptResult
from app.services.privacy import diagnose

IMAGE = "datapilot-sandbox:1"
SECONDS = 60
OUTPUT_LIMIT = 1024 * 1024
LIMITS = ["--rm", "--pull", "never", "--network", "none", "--read-only", "--user", "65534:65534", "--cap-drop", "ALL",
          "--security-opt", "no-new-privileges", "--memory", "384m", "--memory-swap", "384m", "--cpus", "1", "--pids-limit", "64",
          "--log-driver", "none",
          "--tmpfs", "/out:rw,noexec,nosuid,size=20m,mode=1777", "--tmpfs", "/work:rw,noexec,nosuid,size=32m,mode=1777"]


class SandboxUnavailable(RuntimeError):
    pass


@dataclass
class Outcome:
    code: str
    message: str = ""
    result: ScriptResult | None = None


class DockerSandbox:
    def __init__(self, image=IMAGE, seconds=SECONDS, command="docker"):
        self.image, self.seconds, self.command = image, seconds, command

    def check(self):
        """Raise unless Docker answers and the image exists."""
        try:
            done = subprocess.run([self.command, "image", "inspect", "--format", "{{.Id}}", self.image],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise SandboxUnavailable from None
        if done.returncode:
            raise SandboxUnavailable

    def execute(self, source: str, csv_path: Path):
        """Return the raw untrusted envelope."""
        self.check()
        name = f"datapilot-run-{uuid.uuid4().hex}"
        folder = Path(tempfile.mkdtemp(prefix="datapilot-"))
        try:
            shutil.copyfile(csv_path, folder / "data.csv")
            (folder / "analysis.py").write_text(source, encoding="utf-8", newline="\n")
            folder.chmod(0o755)
            for item in folder.iterdir():
                item.chmod(0o644)
            mount = f"type=bind,source={folder},target=/in,readonly"
            with tempfile.TemporaryFile() as sink:
                process = subprocess.Popen([self.command, "run", "--name", name, *LIMITS, "--mount", mount, self.image, str(self.seconds)],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=sink)
                try:
                    # The runner stops the script itself. This limit covers a runner that was attacked.
                    timer = _Killer(self.command, name, self.seconds + 20)
                    with timer:
                        data = process.stdout.read(OUTPUT_LIMIT + 1)
                        if len(data) > OUTPUT_LIMIT:
                            timer.kill()
                        process.stdout.close()
                        code = process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise SandboxUnavailable from None
            if timer.fired:
                return {"exit": -1, "timed_out": True}
            if code in (125, 126, 127):
                raise SandboxUnavailable
            if code == 137 or len(data) > OUTPUT_LIMIT:
                return {"exit": 137, "stderr": ""}
            try:
                envelope = json.loads(data)
            except (ValueError, RecursionError):
                envelope = None
            return envelope if isinstance(envelope, dict) else {"exit": 1, "stderr": ""}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def run(self, source, csv_path, columns) -> Outcome:
        envelope = self.execute(source, csv_path)
        if envelope.get("timed_out"):
            return Outcome("script_timeout", f"The script took longer than {self.seconds} seconds.")
        code = envelope.get("exit")
        if code in (137, -9):
            return Outcome("script_error", "The script was stopped because it used too much memory.")
        if code != 0:
            return Outcome("script_error", diagnose(str(envelope.get("stderr") or "")[-8192:], source, columns))
        return read_result(envelope)


class _Killer:
    def __init__(self, command, name, seconds):
        import threading
        self.command, self.name, self.fired = command, name, False
        self.timer = threading.Timer(seconds, self.fire)
        self.timer.daemon = True

    def fire(self):
        self.fired = True
        self.kill()

    def kill(self):
        subprocess.run([self.command, "kill", self.name], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)

    def __enter__(self):
        self.timer.start()

    def __exit__(self, *_):
        self.timer.cancel()


def read_result(envelope):
    raw = envelope.get("result")
    if not isinstance(raw, str):
        return Outcome("bad_result", "The script finished without writing result.json to the output folder.")
    try:
        result = ScriptResult.model_validate_json(raw)
    except ValidationError as error:
        # Locations are field names of the contract. Input values are left out.
        first = error.errors(include_input=False, include_url=False, include_context=False)[0]
        place = ".".join(str(p) if isinstance(p, int) or re.fullmatch(r"[a-z_]{1,20}", p) and p in FIELDS else "unknown_field" for p in first["loc"])
        return Outcome("bad_result", f"result.json does not follow the contract at {place or 'the top level'} ({first['type'][:40]}).")
    names = envelope.get("charts")
    if not isinstance(names, list) or len(names) < len(result.charts):
        return Outcome("bad_result", "The script has to save one PNG file for each chart in the output folder.")
    return Outcome("ok", result=result)


FIELDS = {"schema", "claims", "charts", "metric", "group", "column", "value", "period", "unit", "denominator", "id", "title", "x_label",
          "y_label", "categories", "series", "name", "values"}
