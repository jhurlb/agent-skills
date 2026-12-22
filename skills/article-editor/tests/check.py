"""Exercise the shipped tools on synthetic documents in a temporary home."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class Editor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()

    def tool(self, name, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-IB", SCRIPTS / (name + ".py"), *args],
            cwd=self.home, env=dict(os.environ, HOME=str(self.home)),
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stdout

    def test_private_term_inside_embedded_archive(self):
        private = self.home / ".config/article-editor/private-terms.txt"
        private.parent.mkdir(parents=True)
        private.write_text("FictionalKeyword\n")
        private.chmod(0o600)
        file = self.home / "test.zip"
        with zipfile.ZipFile(file, "w") as archive:
            archive.writestr("sample.txt", "FictionalKeyword")
        encoded = base64.b64encode(file.read_bytes()).decode()
        draft = self.home / "page.html"
        draft.write_text('<a href="data:application/zip;base64,' + encoded + '">Files</a>')
        out = self.tool("preflight", draft, code=1)
        self.assertIn("private term", out)
        self.assertNotIn("FictionalKeyword", out)
        draft.write_text("Sample text without private labels.")
        self.tool("preflight", draft)

    def test_archive_stays_closed(self):
        file = self.home / "test.zip"
        with zipfile.ZipFile(file, "w") as archive:
            archive.writestr("notes/../sample.txt", "Example")
        self.assertIn("unsafe archive path", self.tool("preflight", file, code=1))
        self.assertFalse((self.home / "sample.txt").exists())

    def test_html(self):
        page = self.home / "page.html"
        page.write_text('<html><h1>A</h1><h3>B</h3><a href="#missing">Go</a>'
                        '<button></button><svg><title>Data</title></svg></html>')
        out = self.tool("reader_check", page, code=1)
        for issue in ("heading level", "anchor", "of button", "document title"):
            self.assertIn(issue, out)
        page.write_text('<html lang="en"><title>Study</title><h1>A</h1><h2 id="b">B</h2>'
                        '<a href="#b">Go</a><button>Show</button></html>')
        self.tool("reader_check", page)

    def test_reversible_lesson(self):
        self.assertFalse(self.tool("lessons", "list").strip())
        args = ("add", "--basis", "preference", "--when", "Presenting study results",
                "--rule", "Label observed and modeled results separately",
                "--check", "Both labels appear before the comparison")
        self.tool("lessons", *args)
        row = json.loads(self.tool("lessons", "list"))
        self.tool("lessons", *args, code=1)
        self.tool("lessons", "retire", row["id"])
        self.assertFalse(self.tool("lessons", "list").strip())
        self.tool("lessons", "restore", row["id"])
        self.assertEqual(json.loads(self.tool("lessons", "list")), row)
        self.assertEqual((self.home / ".local/state/article-editor/lessons.json").stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
