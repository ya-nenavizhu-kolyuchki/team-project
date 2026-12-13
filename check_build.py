"""Run a local ZIP preflight and write a v1 report for CI or the web interface."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

def check_browser(directory):
    from browser_check import run_browser
    from backend.preflight import serve_build

    with serve_build(directory) as url:
        return run_browser(url, strict_startup=True)


def check_build(build, browser_runner=None):
    from backend.preflight import report_for_build

    with TemporaryDirectory(prefix="game-build-") as directory:
        return report_for_build(build, Path(directory), build.name, browser_runner or check_browser)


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

