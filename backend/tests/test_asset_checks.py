"""Archive inspection regression tests; run from the project root."""
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from backend.archive import extract


class AssetChecksTest(unittest.TestCase):
    def inspect(self, files):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with ZipFile(root / "build.zip", "w") as archive:
                archive.writestr("index.html", "<html></html>")
                for name, data in files.items():
                    archive.writestr(name, data)
            output = root / "files"
            output.mkdir()
            result = extract(root / "build.zip", output)
            return {c["id"]: c for c in result["asset_checks"]}

    def test_signatures(self):
        headers = {"jpg": bytes.fromhex("ffd8ff"), "gif": b"GIF89a", "webp": b"RIFF1234WEBP",
                   "woff": b"wOFF", "woff2": b"wOF2", "wasm": b"\0asm", "glb": b"glTF",
                   "dds": b"DDS ", "ktx": bytes.fromhex("ab4b5458203131bb0d0a1a0a"),
                   "ktx2": bytes.fromhex("ab4b5458203230bb0d0a1a0a"), "gz": bytes.fromhex("1f8b08")}
        for ext, header in headers.items():
            with self.subTest(ext=ext):
                checks = self.inspect({"good." + ext: header, "bad." + ext: b"html"})
                check, = checks.values()
                self.assertEqual(check["status"], "issue")
                self.assertEqual([f["location"] for f in check["findings"]], ["bad." + ext])
                self.assertTrue(check["complete"])

    def test_json(self):
        checks = self.inspect({"bad.json": b'{\n"level":}', "ok.json": b'{"ok":true}',
                               "big.json": b" " * 1_000_001, "other.txt": b"{"})
        check = checks["archive.asset_json"]
        self.assertFalse(check["complete"])
        self.assertEqual(check["status"], "issue")
        finding, = check["findings"]
        self.assertEqual(finding["location"], "bad.json")
        self.assertIn("Строка 2", finding["evidence"])
        self.assertEqual(self.inspect({"large.json": b" " * 1_000_001})["archive.asset_json"]["status"], "unverified")
        self.assertEqual(self.inspect({"good.json": b"null"})["archive.asset_json"]["status"], "passed")
