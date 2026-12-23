import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

from links.companies import snapshot
from links.companies.snapshot import (
    REQUIRED_COLUMNS, prepare_csv, require_columns, snapshot_date)
from links.errors import LinksError

HEADER = ",".join(REQUIRED_COLUMNS)
ROW = ",".join(["x", "TS000001"] + [""] * 9)
SPLIT = ",".join(["x", "TS000002"] + [""] * 6) + "\n" + ",,,"
BAD = "x,TS000003"


def csv_bytes(*rows, eol="\n"):
    return "".join(f"{row}\n" for row in (HEADER, *rows)).replace("\n", eol).encode()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.work = self.dir / "work"
        self.work.mkdir()

    def file(self, name, data=b""):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def zip(self, members, name="s-2026-01-01.zip", compression=zipfile.ZIP_DEFLATED):
        path = self.dir / name
        with zipfile.ZipFile(path, "w", compression) as archive:
            for member, data in members.items():
                archive.writestr(member, data)
        return path

    def assert_error(self, message, func, *args):
        with self.assertRaises(LinksError) as caught:
            func(*args)
        self.assertEqual(str(caught.exception), message)

    def extract(self, path):
        with prepare_csv(path, self.work) as prepared:
            return prepared.csv_path.read_bytes()

    # REQ-CH-013
    def test_date_from_file_name(self):
        path = self.file("BasicCompanyDataAsOneFile-2026-12-01.csv")
        self.assertEqual(snapshot_date(path), date(2026, 12, 1))

    # REQ-CH-013
    def test_last_date_wins(self):
        path = self.file("2025-01-01-copy-2026-02-03.zip")
        self.assertEqual(snapshot_date(path), date(2026, 2, 3))

    # REQ-CH-017
    def test_missing_file(self):
        path = self.dir / "none-2026-01-01.csv"
        self.assert_error(f"file not found: {path}", snapshot_date, path)

    # REQ-CH-017
    def test_no_valid_date(self):
        for name in ("snapshot.csv", "snapshot-2026-02-31.csv"):
            self.assert_error(f"no YYYY-MM-DD date in file name: {name}",
                              snapshot_date, self.file(name))

    # REQ-CH-009: no temporary directory for a plain CSV without a split
    def test_csv_is_used_as_is(self):
        for eol in ("\n", "\r\n"):
            path = self.file("s-2026-01-01.csv", csv_bytes(ROW, eol=eol))
            with mock.patch.object(snapshot.tempfile, "TemporaryDirectory") as made:
                with prepare_csv(path, self.work) as prepared:
                    self.assertEqual(prepared.csv_path, path)
                    self.assertEqual((prepared.header_line, prepared.repaired), (1, 0))
                    self.assertEqual(prepared.columns, list(REQUIRED_COLUMNS))
            made.assert_not_called()

    # REQ-CH-030
    def test_csv_with_a_split_is_repaired_in_a_copy(self):
        for eol in ("\n", "\r\n"):
            data = b"\xef\xbb\xbf" + csv_bytes(SPLIT, eol=eol)
            path = self.file("s-2026-01-01.csv", data)
            with prepare_csv(path, self.work) as prepared:
                self.assertEqual(prepared.csv_path.parent.parent, self.work)
                self.assertEqual(prepared.repaired, 1)
                self.assertEqual(prepared.csv_path.read_bytes(),
                                 csv_bytes(SPLIT.replace("\n", ""), eol=eol))
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-009
    def test_zip_is_extracted_beside_the_database_and_removed(self):
        data = csv_bytes(ROW, eol="\r\n")
        path = self.zip({"../../Evil.CSV": data, "readme.txt": b"no"},
                        name="s-2026-01-01.ZIP")
        with prepare_csv(path, self.work) as prepared:
            self.assertEqual(prepared.csv_path.read_bytes(), data)
            self.assertEqual(prepared.csv_path.parent.parent, self.work)
            self.assertEqual(prepared.csv_path.name, "snapshot.csv")
        self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-030: one pass and one CSV
    def test_zip_with_a_split_is_repaired_in_one_pass(self):
        path = self.zip({"a.csv": csv_bytes(SPLIT)})
        with mock.patch.object(snapshot, "check_rows", wraps=snapshot.check_rows) as check:
            with prepare_csv(path, self.work) as prepared:
                [directory] = self.work.iterdir()
                self.assertEqual(list(directory.iterdir()), [prepared.csv_path])
                self.assertEqual(prepared.repaired, 1)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-017
    def test_temporary_files_removed_when_the_load_fails(self):
        path = self.zip({"a.csv": csv_bytes(ROW)})
        for error in (RuntimeError, EOFError):  # EOFError: not to be taken for a bad zip
            with self.assertRaises(error):
                with prepare_csv(path, self.work):
                    raise error()
            self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-017 REQ-CH-028
    def test_bad_rows_and_headers(self):
        cases = [("line 3: too few fields", csv_bytes(ROW, BAD)),
                 ("missing column CompanyName", b""),
                 ("line 1: invalid UTF-8", b"\xff," + csv_bytes())]
        for message, data in cases:
            for path in (self.file("b-2026-01-01.csv", data), self.zip({"a.csv": data})):
                with self.subTest(message, suffix=path.suffix):
                    self.assert_error(message, self.extract, path)
                    self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-017
    def test_bad_zips(self):
        stored = self.zip({"a.csv": b"abcdefgh"}, "crc-2026-01-01.zip", zipfile.ZIP_STORED)
        stored.write_bytes(stored.read_bytes().replace(b"abcdefgh", b"abcdefgX"))
        cases = [
            ("corrupt zip", self.file("junk-2026-01-01.zip", b"not a zip")),
            ("corrupt zip", stored),
            ("zip holds no CSV", self.zip({"a.txt": b""}, "none-2026-01-01.zip")),
            ("zip holds more than one CSV",
             self.zip({"a.csv": b"", "b.csv": b""}, "two-2026-01-01.zip")),
        ]
        for message, path in cases:
            with self.subTest(path.name):
                self.assert_error(message, self.extract, path)
                self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-017: damage found after a bad row or header is still a corrupt zip
    def test_damaged_zip_that_also_has_a_bad_row(self):
        filler = [ROW] * 5000  # so the damage is far past the first bad row
        for data in (csv_bytes(BAD, *filler), b"Other\n" + csv_bytes(*filler)):
            path = self.zip({"a.csv": data}, compression=zipfile.ZIP_STORED)
            raw = bytearray(path.read_bytes())
            raw[raw.rindex(b"TS000001")] ^= 1
            path.write_bytes(raw)
            self.assert_error("corrupt zip", self.extract, path)
            self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-009
    def test_header_names_are_stripped_and_bom_allowed(self):
        line = ",".join(f'" {name} "' for name in REQUIRED_COLUMNS) + ",Extra\r\n"
        path = self.file("h.csv", b"\xef\xbb\xbf" + line.encode())
        with prepare_csv(path, self.work) as prepared:
            self.assertEqual(prepared.columns, [*REQUIRED_COLUMNS, "Extra"])

    # REQ-CH-017
    def test_missing_column(self):
        for column in REQUIRED_COLUMNS:
            names = [n for n in REQUIRED_COLUMNS if n != column]
            self.assert_error(f"missing column {column}", require_columns, names)


if __name__ == "__main__":
    unittest.main()
