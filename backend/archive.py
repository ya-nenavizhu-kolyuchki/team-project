"""Extract a build in a disposable child process; stdout carries its result."""
import json
import re
import stat
import sys
import unicodedata
import zipfile
import zlib
from pathlib import Path, PureWindowsPath

MAX_ENTRIES = 5000
MAX_BYTES = 100_000_000
CHUNK = 64 * 1024


# Each tuple lists allowed starts of a binary format. File extensions that
# share a format (e.g. .jpg/.jpeg) use the same report ID.
SIGNATURES = {
    "jpeg": (b"\xff\xd8\xff",),
    "gif": (b"GIF87a", b"GIF89a"),
    "woff": (b"wOFF",),
    "woff2": (b"wOF2",),
    "wasm": (b"\x00asm",),
    "glb": (b"glTF",),
    "dds": (b"DDS ",),
    "ktx": (b"\xabKTX 11\xbb\r\n\x1a\n",),
    "ktx2": (b"\xabKTX 20\xbb\r\n\x1a\n",),
    "gz": (b"\x1f\x8b\x08",),
}
JSON_LIMIT = 1_000_000


def reject_constant(token):
    raise ValueError(f"Недопустимое значение JSON: {token}")


def inspect_asset(path, name, checks):
    kind = path.suffix.lower().lstrip(".")
    if kind == "jpg":
        kind = "jpeg"
    if kind not in SIGNATURES and kind not in ("webp", "json"):
        return
    is_json = kind == "json"
    label = "Синтаксис JSON" if is_json else f"Формат {kind.upper()}"
    hint = ("Откройте указанный файл и исправьте синтаксис в отмеченной позиции. Затем пересоберите ZIP."
            if is_json else f"Проверьте настройки экспорта: сохраните файл в формате {kind.upper()} "
            "или укажите его фактическое расширение и обновите ссылки.")
    if kind not in checks:
        checks[kind] = dict(id=f"archive.asset_{kind}", description=label, location=None,
                            evidence="", hint=hint, findings=[], status="passed", complete=True)
    check = checks[kind]
    evidence = None
    with path.open("rb") as stream:
        if is_json:
            if path.stat().st_size > JSON_LIMIT:
                check["complete"] = False
                return
            try:
                # The check concerns syntax, not the range of Python integers.
                json.loads(stream.read(), parse_constant=reject_constant, parse_int=str)
            except json.JSONDecodeError as error:
                evidence = f"Строка {error.lineno}, столбец {error.colno}: {error.msg}."
            except UnicodeDecodeError:
                evidence = "Не удалось декодировать текст JSON."
            except RecursionError:
                check["complete"] = False
                return
            except ValueError as error:
                evidence = str(error)
        else:
            header = stream.read(12)
            if kind == "webp":
                valid = header.startswith(b"RIFF") and header[8:12] == b"WEBP"
            else:
                valid = header.startswith(SIGNATURES[kind])
            if not valid:
                evidence = f"Заголовок файла не соответствует формату {kind.upper()}."
    if evidence:
        check["findings"].append(dict(id=name, location=name, description=label,
                                      evidence=evidence, hint=hint))


def asset_results(checks):
    for check in checks.values():
        count = len(check["findings"])
        check["status"] = "issue" if count else ("passed" if check["complete"] else "unverified")
        check["evidence"] = f"Проблем в проверенных файлах: {count}."
        if not check["complete"]:
            check["evidence"] += " Часть JSON пропущена по лимиту 1 МБ или глубине вложенности."
        if check["status"] == "passed":
            check["hint"] = "Исправления не требуются."
    return list(checks.values())


class InvalidBuild(ValueError):
    pass


class ArchiveReader:
    """Bound ZIP metadata reads before zipfile allocates the central directory."""
    def __init__(self, stream):
        self.stream = stream

    def read(self, size=-1):
        if size < 0:
            position = self.stream.tell()
            size = self.stream.seek(0, 2) - position
            self.stream.seek(position)
        if size > 8_000_000:
            raise InvalidBuild("Служебные данные ZIP превышают лимит проверки 8 МБ.")
        return self.stream.read(size)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def extract(source, directory):
    total = 0
    invalid_names = set()
    has_index = False
    empty_index = False
    invalid_png = []
    asset_checks = {}
    with source.open("rb") as stream, zipfile.ZipFile(ArchiveReader(stream)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES:
            raise InvalidBuild("В архиве больше 5 000 записей.")
        if sum(item.file_size for item in entries) > MAX_BYTES:
            raise InvalidBuild("Распакованный объём превышает 100 МБ.")
        for item in entries:
            name = item.orig_filename
            parts = name.removesuffix("/").split("/")
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (any(part in ("", ".", "..") or part.endswith((".", " "))
                    or re.search(r'[\\:<>|"*?\x00-\x1f]', part) or PureWindowsPath(part).is_reserved()
                    for part in parts)
                    or item.flag_bits & 1
                    or kind not in (0, stat.S_IFDIR, stat.S_IFREG)):
                raise InvalidBuild("Недопустимый путь или тип записи ZIP.")
            if name == "index.html" and not item.is_dir():
                has_index = True
                empty_index = item.file_size == 0
            for depth, part in enumerate(parts, 1):
                if " " in part or any("CYRILLIC" in unicodedata.name(ch, "") for ch in part):
                    invalid_names.add("/".join(parts[:depth]))
            target = directory.joinpath(*parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, target.open("xb") as dst:
                if name.lower().endswith(".png"):
                    header = src.peek(8)[:8]
                    if header != b"\x89PNG\r\n\x1a\n":
                        invalid_png.append(name)
                while True:
                    data = src.read(CHUNK)
                    if not data:
                        break
                    total += len(data)
                    if total > MAX_BYTES:
                        raise InvalidBuild("Распакованный объём превышает 100 МБ.")
                    dst.write(data)
            inspect_asset(target, name, asset_checks)
    return {"asset_checks": asset_results(asset_checks), "size": total, "has_index": has_index, "empty_index": empty_index, "invalid_png": sorted(invalid_png), "invalid_names": sorted(invalid_names)}


if __name__ == "__main__":
    try:
        result = extract(Path(sys.argv[1]), Path(sys.argv[2]))
    except InvalidBuild as error:
        result = {"error": str(error)}
    except (zipfile.BadZipFile, RuntimeError, EOFError, ValueError, zlib.error,
            FileExistsError, IsADirectoryError, NotADirectoryError):
        result = {"error": "ZIP повреждён, содержит конфликт путей или использует неподдерживаемый формат."}
    print(json.dumps(result))

