"""Run against local exports of the three team branches (see docs/browser_check.md)."""
import json
import logging
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(root),
                str(root / "libs"), str(root / "game")]

from backend.server import app
from browser_check import run_browser
from scenarios import CASES
from verify import compare

logging.getLogger("werkzeug").setLevel(logging.ERROR)
app.config.update(TESTING=True, BROWSER_RUNNER=run_browser, BROWSER_TIMEOUT_SECONDS=25)
counts = Counter()
output = root / "reports"
output.mkdir(exist_ok=True)
started = time.monotonic()
failed = []
with app.test_client() as client:
    for case in CASES:
        if len(sys.argv) > 2 and case["id"] not in sys.argv[2:]:
            continue
        path = root / "game" / "builds" / case["archive"]
        with path.open("rb") as file:
            response = client.post("/api/checks", data={"build": (file, path.name)})
        if response.status_code != 200:
            raise RuntimeError(response.status)
        report = response.get_json()
        (output / (case["id"] + ".json")).write_bytes(response.data)
        differences = compare(case, report, counts)
        subprocess.run(["node", "--input-type=module", "-e",
                        "import {parseReport} from './frontend/report.ts';"
                        "import {readFileSync} from 'node:fs';"
                        "parseReport(JSON.parse(readFileSync(0,'utf8')))"],
                       cwd=root, input=response.data, check=True)
        print(case["id"], report["duration_ms"], differences or "OK", flush=True)
        if differences:
            failed.append(case["id"])
print(counts, round(time.monotonic() - started, 2), "seconds")
sys.exit(bool(failed))
