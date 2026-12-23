import contextlib
import csv
import importlib.util
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "make_snapshot", Path(__file__).resolve().parent.parent / "scripts" / "make_snapshot.py"
)
make_snapshot = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_snapshot)


def run(*args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return make_snapshot.main([str(a) for a in args])


def read(text):
    rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    return rows[0], rows[1:]


class MakeSnapshotTests(unittest.TestCase):
    # REQ-NFR-001, REQ-NFR-002: the synthetic file used to measure a load.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_csv_has_real_header_layout_and_synthetic_rows(self):
        out = self.dir / "new" / "snap-2026-01-01.csv"
        self.assertEqual(run("--rows", 25, "--out", out), 0)
        header, rows = read(out.read_bytes().decode("utf-8"))
        self.assertIn(" CompanyNumber", header)
        names = [h.strip() for h in header]
        for required in (
            "CompanyName", "CompanyNumber", "CompanyStatus", "CompanyCategory",
            "RegAddress.PostCode", "IncorporationDate", "DissolutionDate",
            "SICCode.SicText_1", "SICCode.SicText_4",
        ):
            self.assertIn(required, names)
        self.assertEqual(len(rows), 25)
        self.assertTrue(all(len(r) == len(header) for r in rows))
        numbers = [r[names.index("CompanyNumber")] for r in rows]
        self.assertEqual(numbers[0], "T0000001")
        self.assertEqual(len(set(numbers)), 25)
        self.assertTrue(all(r[names.index("RegAddress.PostCode")].startswith("ZZ") for r in rows))

    def test_zip_holds_the_same_csv_and_is_repeatable(self):
        first, second = self.dir / "a" / "s-2026-01-01.zip", self.dir / "b" / "s-2026-01-01.zip"
        plain = self.dir / "s-2026-01-01.csv"
        for out in (first, second, plain):
            self.assertEqual(run("--rows", 10, "--out", out), 0)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with zipfile.ZipFile(first) as archive:
            self.assertEqual(archive.namelist(), ["s-2026-01-01.csv"])
            self.assertEqual(archive.read("s-2026-01-01.csv"), plain.read_bytes())
        self.assertEqual(list(self.dir.rglob("*.part")), [])

    def test_bad_arguments_write_nothing(self):
        for args in (
            ("--rows", -1, "--out", self.dir / "x.csv"),
            ("--rows", 10_000_000, "--out", self.dir / "x.csv"),
            ("--rows", 1, "--out", self.dir / "x.txt"),
        ):
            with self.assertRaises(SystemExit) as cm:
                run(*args)
            self.assertEqual(cm.exception.code, 2)
        self.assertEqual(list(self.dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
