"""Run each tool's startup imports in its own process, as the launchers do."""
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
TOOLS = [ROOT / "clip-tool", ROOT / "edit-tool"]


class StartupTests(unittest.TestCase):
    def test_both_servers_import(self):
        for folder in TOOLS:
            with self.subTest(tool=folder.name):
                subprocess.run([sys.executable, "-c", "import server"], cwd=folder,
                               env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=True)

    def test_no_merge_markers_in_application_source(self):
        marker = re.compile(rb"^(?:<{7}(?: |$)|={7}$|>{7}(?: |$))", re.MULTILINE)
        for folder in TOOLS:
            for path in [*folder.iterdir(), *(folder / "vendor").glob("*.js")]:
                if path.suffix in {".py", ".js", ".html"} and path.is_file():
                    with self.subTest(file=path.relative_to(ROOT)):
                        self.assertIsNone(marker.search(path.read_bytes().replace(b"\r\n", b"\n")))
