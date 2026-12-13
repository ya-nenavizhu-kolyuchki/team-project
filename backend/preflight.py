"""Shared ZIP inspection and report generation for CLI and HTTP."""
import json
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from browser_check import BrowserStartupError
from flask import Flask, send_from_directory
from werkzeug.serving import make_server

MAX_UPLOAD = 110_000_000
BROWSER_GROUPS = {
    "resources": [("resources.requests", "Загрузка ресурсов")],
    "javascript": [("javascript.runtime", "Ошибки JavaScript и Promise")],
    "sdk": [("sdk.connection", "Подключение SDK"), ("sdk.init", "Инициализация SDK"),
            ("sdk.ready", "Game Ready")],
}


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


def report_for_build(archive, directory, build_name, browser_runner, *, started=None):
    if started is None:
        started = time.monotonic()
    if archive.stat().st_size > MAX_UPLOAD:
        result = {"error": "Размер файла ZIP превышает лимит приёма 110 МБ."}
    else:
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
    execution_error = None
    observed = {}
    if result.get("has_index") is False:
        reason = "В корне ZIP отсутствует index.html."
    else:
        reason = result.get("error", result.get("incomplete", "Браузерная проверка не вернула результат группы."))
    if result.get("has_index"):
        try:
            observed = {group["id"]: group for group in browser_runner(directory)}
        except BrowserStartupError as error:
            reason = str(error)
            execution_error = dict(code="browser_startup", message=reason)
        except TimeoutError:
            reason = "Истёк таймаут браузерной проверки."
    for group, checks in BROWSER_GROUPS.items():
        groups.append(observed.get(group) or dict(id=group, checks=[
            dict(check(ident, "unverified", reason, "Повторите после устранения причины."), description=title)
            for ident, title in checks
        ]))
    report = dict(schema_version=1, run_id=uuid.uuid4().hex, build_name=build_name,
                  duration_ms=round((time.monotonic() - started) * 1000), groups=groups)
    if execution_error is not None:
        report["execution_error"] = execution_error
    return report
