"""Run the 20 generated test builds through the local upload API."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from backend.server import app

ROOT = Path(__file__).resolve().parent
GAME = ROOT / "game"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True, help="Empty directory for new JSON reports")
    args = parser.parse_args(argv)
    output = args.reports.resolve()
    cases = json.loads((GAME / "expected-results.json").read_text(encoding="utf-8"))
    builds = GAME / "builds"
    if any(not (builds / case["archive"]).is_file() for case in cases):
        parser.error("Сначала соберите ZIP командой python3 game/generate.py --all.")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("Для нового прогона укажите пустую папку.")

    started = time.monotonic()
    with app.test_client() as client:
        for case in cases:
            build = builds / case["archive"]
            with build.open("rb") as stream:
                response = client.post("/api/checks", data={"build": (stream, build.name)})
            if not response.is_json:
                print(f"{build.name}: HTTP {response.status_code}", file=sys.stderr)
                return 2
            report = response.get_json()
            (output / (case["id"] + ".json")).write_bytes(response.data)
            if report.get("execution_error"):
                print(report["execution_error"]["message"], file=sys.stderr)
                return 2
            print(f"{case['id']}: {report['duration_ms']} мс", flush=True)
    print(f"Общее время прогона: {time.monotonic() - started:.1f} с", flush=True)
    return subprocess.run([sys.executable, str(GAME / "verify.py"), "--reports", str(output)],
                          cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
