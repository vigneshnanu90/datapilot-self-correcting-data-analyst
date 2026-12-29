"""Run one analysis script and print a small JSON envelope.

The generated script shares this container, so the API treats the envelope as untrusted.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

OUT = Path("/out")
RESULT_LIMIT = 512 * 1024
ERROR_LIMIT = 8 * 1024


def tail(path):
    data = path.read_bytes()[-ERROR_LIMIT:] if path.exists() else b""
    return data.decode("utf-8", "replace")


def main():
    seconds = int(sys.argv[1])
    env = {"PATH": os.environ["PATH"], "HOME": "/work", "TMPDIR": "/work", "PYTHONHASHSEED": "0", "MPLBACKEND": "Agg",
           "MPLCONFIGDIR": "/work/mpl", "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1"}
    subprocess.run(["cp", "-r", "/opt/mpl", "/work/mpl"], check=False)
    errors = Path("/work/errors.txt")
    timed_out = False
    with errors.open("wb") as sink:
        try:
            code = subprocess.run([sys.executable, "/in/analysis.py", "/in/data.csv", str(OUT)], env=env, cwd=OUT,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=sink,
                                  timeout=seconds).returncode
        except subprocess.TimeoutExpired:
            code, timed_out = -1, True
    envelope = {"exit": code, "timed_out": timed_out, "stderr": tail(errors) if code else "", "result": None, "charts": []}
    result = OUT / "result.json"
    if code == 0 and result.is_file() and not result.is_symlink():
        if result.stat().st_size <= RESULT_LIMIT:
            envelope["result"] = result.read_text(encoding="utf-8", errors="replace")
        else:
            envelope.update(exit=1, stderr="ResultTooLarge: result.json is too large")
    envelope["charts"] = sorted(p.name[:80] for p in OUT.glob("*.png") if p.is_file() and p.stat().st_size)[:8]
    print(json.dumps(envelope))


if __name__ == "__main__":
    main()
