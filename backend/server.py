"""Local upload API. Start with: python -m backend.server"""
import json
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from browser_check import run_browser
from flask import Flask, abort, request, send_from_directory
from werkzeug.serving import make_server
from werkzeug.exceptions import RequestEntityTooLarge

MAX_UPLOAD = 110_000_000
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=MAX_UPLOAD + 64_000, MAX_FORM_PARTS=1,
                  BROWSER_RUNNER=run_browser, BROWSER_TIMEOUT_SECONDS=25)
active = threading.BoundedSemaphore(1)


def check(check_id, status, evidence, hint, findings=None):
    return dict(id=check_id, description=check_id, location=None, status=status,
                evidence=evidence, hint=hint, findings=findings or [])


@contextmanager
def serve_build(directory):
    static = Flask("game_build", static_folder=None)

    @static.get("/<path:asset>")
    def serve_asset(asset):
        return send_from_directory(directory, asset)

    server = make_server("127.0.0.1", 0, static)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/index.html"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@app.get("/")
@app.get("/<path:asset>")
def frontend(asset="index.html"):
    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    return send_from_directory(dist, asset)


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
        archive_checks = [verdict]
        if "has_index" in result:
            index_hint = "Добавьте index.html в корень ZIP с точным регистром имени."
            if not result["has_index"]:
                nested = next((p for p in directory.rglob("index.html")
                               if p.is_file() and p.name == "index.html" and p.parent != directory), None)
                if nested is not None:
                    index_hint = (f"В архиве найден «{nested.relative_to(directory)}». Если это стартовая "
                                  "страница игры, упакуйте содержимое её папки так, чтобы index.html "
                                  "лежал в корне ZIP. Проверьте относительные пути к ресурсам.")
            for ident, description, paths, hint in (
                ("archive.index", "index.html в корне", [] if result["has_index"] else ["index.html"],
                 index_hint),
                ("archive.names", "Имена файлов и папок", result["invalid_names"],
                 "Для указанного файла или папки выберите имя латиницей без пробелов. Обновите пути в HTML, CSS и JavaScript, пересоберите ZIP и проверьте загрузку ресурсов."),
            ):
                findings = [dict(id=path, description=description, location=path,
                                 evidence=f"Нет файла {path} в корне ZIP." if ident == "archive.index"
                                 else f"В имени есть пробел или кириллица: {path}", hint=hint)
                            for path in paths]
                entry = check(ident, "issue" if findings else "passed",
                              findings[0]["evidence"] if findings else "Проверка пройдена.",
                              hint if findings else "Исправления не требуются.", findings)
                entry["description"] = description
                archive_checks.append(entry)
            for key, title, paths, evidence, tip in (
                ("archive.empty_index", "Содержимое стартовой страницы",
                 ["index.html"] if result["empty_index"] else [], "Файл содержит 0 байт.",
                 "Проверьте результат экспорта игры и замените пустой index.html стартовой страницей."),
                ("archive.png_signature", "Формат файлов PNG", result["invalid_png"],
                 "Начало файла не соответствует формату PNG.",
                 "Откройте исходное изображение, экспортируйте его как PNG или исправьте расширение и ссылки в игре."),
            ):
                if key == "archive.empty_index" and not result["has_index"]:
                    continue
                findings = [dict(id=path, description=title, location=path,
                                 evidence=evidence, hint=tip) for path in paths]
                entry = check(key, "issue" if findings else "passed",
                              evidence if findings else "Проверка пройдена.",
                              tip if findings else "Исправления не требуются.", findings)
                entry["description"] = title
                archive_checks.append(entry)
            archive_checks.extend(result["asset_checks"])
        groups = [dict(id="archive", checks=archive_checks)]
        reason = "Браузерная проверка ещё не подключена." if verdict["status"] == "passed" else verdict["evidence"]
        if result.get("has_index") is False:
            reason = "В корне ZIP отсутствует index.html."
        observed = {}
        runner = app.config.get("BROWSER_RUNNER")
        if result.get("has_index") and runner is not None:
            try:
                with serve_build(directory) as url:
                    browser_groups = runner(url, app.config["BROWSER_TIMEOUT_SECONDS"])
                    observed = {group["id"]: group for group in browser_groups}
                reason = "Браузерная проверка не вернула результат группы."
            except TimeoutError:
                reason = "Истёк таймаут браузерной проверки."
            except Exception:
                app.logger.exception("Ошибка браузерной проверки")
                reason = "Браузерная проверка прервана."
        for group, ids in (("resources", ["resources.requests"]), ("javascript", ["javascript.runtime", "javascript.console"]),
                           ("sdk", ["sdk.connection", "sdk.init", "sdk.ready"])):
            if group in observed:
                groups.append(observed[group])
                continue
            groups.append(dict(id=group, checks=[
                check(i, "unverified", reason, "Повторите после устранения причины.") for i in ids]))
        return dict(schema_version=1, run_id=uuid.uuid4().hex, build_name=build.filename,
                    duration_ms=round((time.monotonic() - start) * 1000), groups=groups)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
