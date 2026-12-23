import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from links.companies.snapshot import (
    REQUIRED_COLUMNS, open_csv, read_header, snapshot_date)
from links.errors import LinksError

HEADER = ",".join(REQUIRED_COLUMNS)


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
        with open_csv(path, self.work) as csv_path:
            return csv_path.read_bytes()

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

    # REQ-CH-009
    def test_csv_is_used_as_is(self):
        path = self.file("s-2026-01-01.csv", b"x")
        with open_csv(path, self.work) as csv_path:
            self.assertEqual(csv_path, path)
        self.assertTrue(path.exists())

    # REQ-CH-009
    def test_zip_is_extracted_beside_the_database_and_removed(self):
        path = self.zip({"../../Evil.CSV": b"a,b\r\n", "readme.txt": b"no"},
                        name="s-2026-01-01.ZIP")
        with open_csv(path, self.work) as csv_path:
            self.assertEqual(csv_path.read_bytes(), b"a,b\r\n")
            self.assertEqual(csv_path.parent.parent, self.work)
            self.assertEqual(csv_path.name, "snapshot.csv")
        self.assertEqual(list(self.work.iterdir()), [])

    # REQ-CH-017
    def test_temporary_files_removed_when_the_load_fails(self):
        path = self.zip({"a.csv": b"x"})
        for error in (RuntimeError, EOFError):  # EOFError: not to be taken for a bad zip
            with self.assertRaises(error):
                with open_csv(path, self.work):
                    raise error()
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

    # REQ-CH-009
    def test_header_names_are_stripped_and_bom_allowed(self):
        line = ",".join(f'" {name} "' for name in REQUIRED_COLUMNS) + ",Extra\r\n"
        path = self.file("h.csv", b"\xef\xbb\xbf" + line.encode())
        self.assertEqual(read_header(path), [*REQUIRED_COLUMNS, "Extra"])

    # REQ-CH-017
    def test_missing_column(self):
        for column in REQUIRED_COLUMNS:
            header = ",".join(n for n in REQUIRED_COLUMNS if n != column)
            self.assert_error(f"missing column {column}", read_header,
                              self.file("h.csv", header.encode()))
        self.assert_error("missing column CompanyName", read_header, self.file("e.csv"))

    # REQ-CH-017
    def test_bad_bytes_in_a_data_row_are_left_to_the_load(self):
        path = self.file("h.csv", HEADER.encode() + b"\n\xff\n")
        self.assertEqual(read_header(path), list(REQUIRED_COLUMNS))

    # REQ-CH-017
    def test_bad_header_line(self):
        for data, cause in ((b"\xff," + HEADER.encode(), "invalid UTF-8"),
                            (b'"CompanyName', "unterminated quoted field"),
                            (b'"Company"Name,x', "malformed quoting"),
                            (b"x" * 200_000, "field too large")):
            with self.subTest(cause):
                self.assert_error(f"line 1: {cause}", read_header, self.file("h.csv", data))


if __name__ == "__main__":
    unittest.main()
