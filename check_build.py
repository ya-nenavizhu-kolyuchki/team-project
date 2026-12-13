"""Run a local ZIP preflight and write a v1 report for CI or the web interface."""

import argparse
import json
import re
import shutil
import stat
import sys
import time
from unicodedata import name as unicode_name
from urllib.parse import urlsplit
from zlib import error as ZlibError
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import NAMESPACE_URL, uuid4, uuid5
from zipfile import BadZipFile, ZipFile

MAX_BYTES = 100_000_000
MAX_ENTRIES = 5_000
MAX_ZIP_BYTES = 110_000_000
BAD_ZIP = "ZIP повреждён, содержит конфликт путей или использует неподдерживаемый формат."
ZIP_HINT = "Проверьте содержимое ZIP и пересоберите архив."
BROWSER_GROUPS = {
    "resources": [("resources.requests", "Загрузка ресурсов")],
    "javascript": [("javascript.runtime", "Ошибки JavaScript и Promise")],
    "sdk": [("sdk.connection", "Подключение SDK"), ("sdk.init", "Инициализация SDK"),
            ("sdk.ready", "Game Ready")],
}
WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)


def entry(ident, description, evidence, hint, *, location=None):
    return dict(id=ident, description=description, location=location, evidence=evidence, hint=hint)


def result(ident, description, evidence, *, findings=(), unverified=False):
    return dict(entry(ident, description, evidence, "Проверьте детали отчёта."), findings=list(findings),
                status="issue" if findings else "unverified" if unverified else "passed")


def inspect_zip(archive, directory):
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES:
        return {"error": "В архиве больше 5 000 записей."}
    if sum(info.file_size for info in entries) > MAX_BYTES:
        return {"error": "Распакованный объём превышает 100 МБ."}

    invalid_names = set()
    safe_paths = {}
    seen = set()
    for info in entries:
        name = info.orig_filename
        parts = name.removesuffix("/").split("/")
        mode = stat.S_IFMT(info.external_attr >> 16)
        safe = (
            mode in (0, stat.S_IFREG, stat.S_IFDIR)
            and not info.flag_bits & 1
            and all(part not in ("", ".", "..") and not part.endswith((".", " "))
                    and not re.search(r'[\\:<>|"*?\x00-\x1f]', part)
                    and not WINDOWS_RESERVED.match(part) for part in parts)
        )
        key = "/".join(parts)
        if not safe:
            return {"error": "Недопустимый путь или тип записи ZIP."}
        if key in seen:
            return {"error": BAD_ZIP}
        seen.add(key)
        safe_paths[info] = PurePosixPath(*parts)
        for depth, part in enumerate(parts, 1):
            if " " in part or any("CYRILLIC" in unicode_name(ch, "") for ch in part):
                invalid_names.add("/".join(parts[:depth]))

    files = {path for info, path in safe_paths.items() if not info.is_dir()}
    directories = {path for info, path in safe_paths.items() if info.is_dir()}
    if any(parent in files
           for path in files | directories for parent in path.parents):
        return {"error": BAD_ZIP}

    for info, path in safe_paths.items():
        dest = directory.joinpath(*path.parts)
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, dest.open("xb") as target:
                shutil.copyfileobj(source, target)
    return {
        "size": sum(info.file_size for info in entries if not info.is_dir()),
        "has_index": PurePosixPath("index.html") in files,
        "invalid_names": sorted(invalid_names),
    }


def archive_checks(build, directory):
    if build.stat().st_size > MAX_ZIP_BYTES:
        return {"error": "Размер файла ZIP превышает лимит приёма 110 МБ."}
    try:
        with ZipFile(build) as archive:
            return inspect_zip(archive, directory)
    except (BadZipFile, NotImplementedError, RuntimeError, EOFError, ValueError, ZlibError,
            FileExistsError, IsADirectoryError, NotADirectoryError):
        return {"error": BAD_ZIP}


def archive_report(inspection):
    unpack_id = "archive.unpack"
    if "error" in inspection:
        message = inspection["error"]
        ident = f"{unpack_id}.{uuid5(NAMESPACE_URL, message)}"
        finding = entry(ident, "Ошибка распаковки", message, ZIP_HINT)
        return [result(unpack_id, unpack_id, message, findings=[finding])]

    checks = [result(unpack_id, unpack_id, f"Распаковано {inspection['size']} байт.")]
    missing_index = [] if inspection["has_index"] else [
        entry("index.html", "index.html в корне", "Нет файла index.html в корне ZIP.",
              "Добавьте index.html в корень ZIP с точным регистром имени.", location="index.html")
    ]
    bad_names = [
        entry(path, "Имена файлов и папок", f"В имени есть пробел или кириллица: {path}",
              "Уберите пробелы и кириллицу из имени и обновите ссылки в игре.", location=path)
        for path in inspection["invalid_names"]
    ]
    for ident, description, findings in (
        ("archive.index", "index.html в корне", missing_index),
        ("archive.names", "Имена файлов и папок", bad_names),
    ):
        evidence = findings[0]["evidence"] if findings else "Проверка пройдена."
        checks.append(result(ident, description, evidence, findings=findings))
    return checks


class BrowserUnavailable(RuntimeError):
    """The CLI could not start a Chromium session."""


def skipped_browser(reason):
    return [
        dict(id=group, checks=[result(ident, label, reason, unverified=True)
                               for ident, label in checks])
        for group, checks in BROWSER_GROUPS.items()
    ]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def send_head(self):
        # Match the upload API: only serve explicitly requested files.
        if urlsplit(self.path).path.endswith("/") or not Path(self.translate_path(self.path)).is_file():
            self.send_error(404)
            return None
        return super().send_head()


def check_browser(directory):
    from browser_check import BrowserStartupError, run_browser

    handler = partial(QuietHandler, directory=directory)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return run_browser(f"http://127.0.0.1:{server.server_port}/index.html", strict_startup=True)
        except BrowserStartupError as error:
            raise BrowserUnavailable(str(error)) from error
        finally:
            server.shutdown()
            thread.join()


def check_build(build, browser_runner=None):
    begin = time.monotonic()
    browser_runner = browser_runner or check_browser
    startup_failure = None
    with TemporaryDirectory(prefix="game-build-") as workdir:
        directory = Path(workdir)
        inspection = archive_checks(build, directory)
        archive = archive_report(inspection)
        if inspection.get("has_index"):
            try:
                browser = browser_runner(directory)
            except BrowserUnavailable as error:
                startup_failure = str(error)
                browser = skipped_browser(startup_failure)
        else:
            reason = inspection.get("error", "В корне ZIP отсутствует index.html.")
            browser = skipped_browser(reason)

    report = dict(schema_version=1, run_id=uuid4().hex, build_name=build.name,
                  duration_ms=round((time.monotonic() - begin) * 1000),
                  groups=[dict(id="archive", checks=archive), *browser])
    if startup_failure is not None:
        report["execution_error"] = dict(code="browser_startup", message=startup_failure)
    return report


def summary(report):
    checks = [check for group in report["groups"] for check in group["checks"]]
    return (sum(len(check["findings"]) for check in checks),
            sum(check["status"] == "unverified" or check.get("complete") is False for check in checks))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="ZIP с браузерной игрой")
    parser.add_argument("--out", type=Path, help="Сохранить JSON в файл. По умолчанию выводится в stdout.")
    parser.add_argument("--fail-on-unverified", action="store_true", help="Вернуть 3 при неполной проверке без находок")
    args = parser.parse_args(argv)
    try:
        if args.out and (
            args.out.resolve() == args.build.resolve()
            or (args.out.exists() and args.out.samefile(args.build))
        ):
            raise ValueError("Пути к ZIP и выходному JSON должны различаться")
        report = check_build(args.build)
        document = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.write_text(document, encoding="utf-8")
        else:
            sys.stdout.buffer.write(document.encode("utf-8"))
    except (OSError, ImportError, ValueError) as error:
        print(f"Проверка не запущена: {error}", file=sys.stderr)
        return 2

    issues, unverified = summary(report)
    print(f"Подтверждённых проблем: {issues} · Неполных проверок: {unverified}", file=sys.stderr)
    if "execution_error" in report:
        print(report["execution_error"]["message"], file=sys.stderr)
        return 2
    if issues:
        return 1
    return 3 if args.fail_on_unverified and unverified else 0


if __name__ == "__main__":
    raise SystemExit(main())
