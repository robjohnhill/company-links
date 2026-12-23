import io
import unittest
from contextlib import redirect_stdout

from links import __version__
from links.__main__ import main


class CliTests(unittest.TestCase):
    def test_version(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"links {__version__}")


if __name__ == "__main__":
    unittest.main()
