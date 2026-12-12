"""Local upload API. Start with: python -m backend.server"""
import json
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Flask, abort, request
from werkzeug.exceptions import RequestEntityTooLarge

MAX_UPLOAD = 110_000_000
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=MAX_UPLOAD + 64_000, MAX_FORM_PARTS=1)
active = threading.BoundedSemaphore(1)


def check(check_id, status, evidence, hint, findings=None):
    return dict(id=check_id, description=check_id, location=None, status=status,
                evidence=evidence, hint=hint, findings=findings or [])


@app.post("/api/checks")
def upload():
    if not active.acquire(blocking=False):
        abort(429)
    try:
        return process_upload()
    finally:
        active.release()


def process_upload():
    start = time.monotonic()
    build = request.files.get("build")
    if build is None or not build.filename:
        abort(400)
    if build.stream.seek(0, 2) > MAX_UPLOAD:
        raise RequestEntityTooLarge()
    build.stream.seek(0)
    with TemporaryDirectory(prefix="game-build-") as temp:
        workspace = Path(temp)
        archive = workspace / "upload.zip"
        directory = workspace / "build"
        directory.mkdir()
        build.save(archive)
        try:
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("archive.py")), str(archive), str(directory)],
                capture_output=True, timeout=15, check=True, text=True)
            result = json.loads(proc.stdout)
        except subprocess.TimeoutExpired:
            result = {"incomplete": "Проверка ZIP остановлена через 15 секунд."}
        except subprocess.CalledProcessError:
            result = {"incomplete": "Процесс распаковки завершился со сбоем."}

        ident = "archive.unpack"
        if "error" in result:
            message = result["error"]
            hint = "Проверьте содержимое ZIP и пересоберите архив."
            finding = dict(id=ident + "." + str(uuid.uuid5(uuid.NAMESPACE_URL, message)),
                           description="Ошибка распаковки", location=None, evidence=message, hint=hint)
            verdict = check(ident, "issue", message, hint, [finding])
        elif "incomplete" in result:
            verdict = check(ident, "unverified", result["incomplete"], "Повторите проверку.")
        else:
            verdict = check(ident, "passed", f"Распаковано {result['size']} байт.", "Исправления не требуются.")
        groups = [dict(id="archive", checks=[verdict])]
        reason = "Браузерная проверка ещё не подключена." if verdict["status"] == "passed" else verdict["evidence"]
        for group, ids in (("resources", ["resources.requests"]), ("javascript", ["javascript.runtime"]),
                           ("sdk", ["sdk.connection", "sdk.init", "sdk.ready"])):
            groups.append(dict(id=group, checks=[
                check(i, "unverified", reason, "Повторите после устранения причины.") for i in ids]))
        return dict(schema_version=1, run_id=uuid.uuid4().hex, build_name=build.filename,
                    duration_ms=round((time.monotonic() - start) * 1000), groups=groups)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
