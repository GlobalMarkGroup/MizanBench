"""The package version is stated in two places (pyproject.toml and
src/mizanbench/__init__.py). These tests fail the moment they disagree, and
check that `mizanbench --version` reports it.
"""
import contextlib
import io
import re
import unittest
from pathlib import Path

import mizanbench
from mizanbench.cli import main

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def pyproject_version() -> str:
    text = PYPROJECT.read_text()
    try:
        import tomllib  # Python 3.11+
    except ImportError:  # Python 3.10: read the [project] table by hand
        section = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
        match = re.search(r'^version\s*=\s*"([^"]+)"', section.group(1), re.M)
        return match.group(1)
    return tomllib.loads(text)["project"]["version"]


class TestVersion(unittest.TestCase):
    def test_init_matches_pyproject(self):
        self.assertEqual(mizanbench.__version__, pyproject_version())

    def test_version_is_0_1_2(self):
        self.assertEqual(mizanbench.__version__, "0.1.2")

    def test_cli_version_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"mizanbench {pyproject_version()}")


if __name__ == "__main__":
    unittest.main()
