"""Extract a build in a disposable child process; stdout carries its result."""
import json
import stat
import sys
import unicodedata
import zipfile
import zlib
from pathlib import Path, PureWindowsPath

MAX_ENTRIES = 5000
MAX_BYTES = 100_000_000
CHUNK = 64 * 1024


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
            if (any(part in ("", ".", "..") for part in parts)
                    or "\\" in name or "\x00" in name or PureWindowsPath(name).drive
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
    return {"size": total, "has_index": has_index, "empty_index": empty_index, "invalid_png": sorted(invalid_png), "invalid_names": sorted(invalid_names)}


if __name__ == "__main__":
    try:
        result = extract(Path(sys.argv[1]), Path(sys.argv[2]))
    except InvalidBuild as error:
        result = {"error": str(error)}
    except (zipfile.BadZipFile, RuntimeError, EOFError, ValueError, zlib.error,
            FileExistsError, IsADirectoryError, NotADirectoryError):
        result = {"error": "ZIP повреждён, содержит конфликт путей или использует неподдерживаемый формат."}
    print(json.dumps(result))
