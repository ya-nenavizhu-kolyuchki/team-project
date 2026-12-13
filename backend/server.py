"""Local upload API. Start with: python -m backend.server."""
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time

from flask import Flask, abort, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge

from browser_check import run_browser
from .preflight import MAX_UPLOAD, report_for_build, serve_build

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=MAX_UPLOAD + 64_000, MAX_FORM_PARTS=1,
                  BROWSER_RUNNER=partial(run_browser, strict_startup=True),
                  BROWSER_TIMEOUT_SECONDS=25)
active = threading.BoundedSemaphore(1)
DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


@app.get("/")
@app.get("/<path:asset>")
def frontend(asset="index.html"):
    if asset == "index.html":
        index = DIST / asset
        if not index.is_file():
            abort(503, description="Сначала запустите npm run build --prefix frontend.")
        return app.response_class(index.read_text(encoding="utf-8").replace(
            'data-mode="demo"', 'data-mode="api"', 1), mimetype="text/html")
    return send_from_directory(DIST, asset)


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

    def browser_runner(directory):
        with serve_build(directory) as url:
            return app.config["BROWSER_RUNNER"](url, app.config["BROWSER_TIMEOUT_SECONDS"])

    with TemporaryDirectory(prefix="game-build-") as temp:
        workspace = Path(temp)
        archive = workspace / "upload.zip"
        directory = workspace / "build"
        directory.mkdir()
        build.save(archive)
        return report_for_build(archive, directory, build.filename, browser_runner, started=start)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
