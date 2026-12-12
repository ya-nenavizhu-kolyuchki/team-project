"""Run a local ZIP preflight and write a v1 report for CI or the web interface."""

import argparse
import json
import re
import shutil
import stat
import sys
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

MAX_BYTES = 100_000_000
MAX_ENTRIES = 5_000
MAX_ZIP_BYTES = MAX_BYTES + 2_000_000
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
    findings = []
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES:
        return [entry("entry-limit", "Слишком много записей в ZIP", f"Лимит записей — {MAX_ENTRIES}.",
                      "Уберите лишние файлы перед упаковкой.")], False
    if sum(info.file_size for info in entries) > MAX_BYTES:
        return [entry("size-exceeded", "Распакованный объём превышает 100 МБ",
                      "Суммарный заявленный размер файлов выше лимита.",
                      "Уменьшите суммарный размер файлов.")], False

    safe_paths = {}
    seen = set()
    for info in entries:
        name = info.orig_filename
        parts = name.rstrip("/").split("/")
        mode = stat.S_IFMT(info.external_attr >> 16)
        safe = (
            mode in (0, stat.S_IFREG, stat.S_IFDIR)
            and not info.flag_bits & 1
            and all(part not in ("", ".", "..") and not part.endswith((".", " "))
                    and not re.search(r'[\\:<>|"*?\x00-\x1f]', part)
                    and not WINDOWS_RESERVED.match(part) for part in parts)
        )
        key = "/".join(parts).casefold()
        if not safe or key in seen:
            findings.append(entry(f"unsafe-entry-{len(findings) + 1}", "Некорректная запись ZIP",
                                  "Путь, тип файла, шифрование или дублирование не допускают распаковку.",
                                  "Удалите запись и запакуйте обычные файлы.", location=name or None))
            return findings, False
        seen.add(key)
        safe_paths[info] = PurePosixPath(*parts)

        if " " in name or re.search(r"[\u0400-\u052f]", name):
            findings.append(entry("invalid-name:" + name, "В имени есть пробел или кириллица", name,
                                  "Переименуйте файл латиницей без пробелов.", location=name))

    files = {path for info, path in safe_paths.items() if not info.is_dir()}
    if PurePosixPath("index.html") not in files:
        findings.append(entry("index.html", "Нет index.html в корне ZIP", "В корне ZIP нет файла index.html.",
                              "Добавьте index.html в корень.", location="index.html"))
        return findings, False
    directories = {path for info, path in safe_paths.items() if info.is_dir()}
    file_keys = {path.as_posix().casefold() for path in files}
    if any(parent.as_posix().casefold() in file_keys
           for path in files | directories for parent in path.parents):
        findings.append(entry("path-conflict", "Файл и папка имеют совпадающий путь",
                              "Нельзя создать каталог, поскольку по этому пути уже находится файл.",
                              "Устраните конфликт путей в архиве."))
        return findings, False

    for info, path in safe_paths.items():
        dest = directory.joinpath(*path.parts)
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, dest.open("xb") as target:
                shutil.copyfileobj(source, target)
    return findings, True


def archive_checks(build, directory):
    try:
        if build.stat().st_size > MAX_ZIP_BYTES:
            return [entry("zip-size", "ZIP слишком большой", "Размер файла ZIP превышает лимит приёма.",
                          "Уменьшите размер ZIP.")], False
        with ZipFile(build) as archive:
            return inspect_zip(archive, directory)
    except (BadZipFile, NotImplementedError, RuntimeError):
        return [entry("invalid-zip", "Невозможно прочитать ZIP", "Архив повреждён или использует неподдерживаемый формат.",
                      "Пересоберите ZIP с обычным сжатием.")], False


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass


def check_browser(directory):
    from browser_check import run_browser

    handler = partial(QuietHandler, directory=directory)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return run_browser(f"http://127.0.0.1:{server.server_port}/index.html")
        finally:
            server.shutdown()
            thread.join()


def check_build(build, browser_runner=check_browser):
    begin = time.monotonic()
    with TemporaryDirectory(prefix="game-build-") as workdir:
        directory = Path(workdir)
        findings, runnable = archive_checks(build, directory)
        index_findings = [finding for finding in findings if finding["id"] == "index.html"]
        structure_findings = [finding for finding in findings if finding["id"] != "index.html"]
        archive = [result("archive.structure", "Структура ZIP и размер",
                          "Проверка структуры архива завершена.", findings=structure_findings)]
        if runnable or index_findings:
            archive.append(result("archive.index", "index.html в корне",
                                  "Проверено наличие index.html в корне ZIP.", findings=index_findings))
        if runnable:
            browser = browser_runner(directory)
        else:
            browser = [
                dict(id=group, checks=[result(ident, label, "ZIP не допущен к запуску.",
                                              unverified=True) for ident, label in checks])
                for group, checks in BROWSER_GROUPS.items()
            ]
    return dict(schema_version=1, run_id=uuid4().hex, build_name=build.name,
                duration_ms=round((time.monotonic() - begin) * 1000),
                groups=[dict(id="archive", checks=archive), *browser])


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
        if args.out and args.out.resolve() == args.build.resolve():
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
    if issues:
        return 1
    return 3 if args.fail_on_unverified and unverified else 0


if __name__ == "__main__":
    raise SystemExit(main())
