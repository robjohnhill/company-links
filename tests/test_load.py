import csv
import io
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import duckdb

from links.companies import load, snapshot
from links.companies.diagnose import RowCheck
from links.companies.load import load_companies
from links.companies.snapshot import REQUIRED_COLUMNS
from links.errors import LinksError

# A surplus column last, as in the real layout; some names have a leading space.
HEADER = [*REQUIRED_COLUMNS, "ConfStmtLastMadeUpDate"]
HEADER_LINE = ",".join(HEADER).replace("CompanyNumber", " CompanyNumber") + "\n"
OLD = "BasicCompanyDataAsOneFile-2026-11-01.csv"
NEW = "BasicCompanyDataAsOneFile-2026-12-01.csv"
SECRETS = ("VERMILION", "OTTER", "TS000777")


def record(number="TS000001", name="ALPHA TEST LTD", **values):
    fields = {"CompanyName": name, "CompanyNumber": number, **values}
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerow(
        [fields.get(column, "") for column in HEADER])
    return out.getvalue()


class LoadTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.db = self.dir / "db" / "links.duckdb"

    def write(self, body, name=NEW, eol="\n"):
        path = self.dir / name
        data = body if isinstance(body, bytes) else body.encode()
        path.write_bytes((HEADER_LINE.encode() + data).replace(b"\n", eol.encode()))
        return path

    def load(self, body, name=NEW):
        return load_companies(self.db, self.write(body, name))

    def query(self, sql):
        con = duckdb.connect(str(self.db), read_only=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def one(self, column, **values):
        """Load one company and return a stored column."""
        self.load(record(**values))
        [(value,)] = self.query(f"SELECT {column} FROM companies")
        return value

    def contents(self):
        return (self.query("SELECT * FROM companies ORDER BY company_number"),
                self.query("SELECT * FROM load_runs ORDER BY finished_at"))

    def assert_fails_unchanged(self, path, message=None):
        """The load fails, changes nothing and leaves no temporary files."""
        before = self.contents()
        with self.assertRaises(Exception) as caught:
            load_companies(self.db, path)
        if message is not None:
            self.assertIsInstance(caught.exception, LinksError)
            self.assertEqual(str(caught.exception), message)
        self.assertEqual(self.contents(), before)
        self.assertEqual([p.name for p in self.db.parent.iterdir()], [self.db.name])
        return caught.exception

    # REQ-CH-009 REQ-CH-013 REQ-CH-024
    def test_csv_and_zip_load_into_a_new_database(self):
        body = record("TS000001", CompanyStatus="Active", CompanyCategory="Private",
                      **{"RegAddress.PostCode": "zz11zz"}) + record("TS000002", "")
        zipped = self.dir / NEW.replace(".csv", ".zip")
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("other-2020-01-01.csv", HEADER_LINE + body)
        for path in (self.write(body), zipped):
            with self.subTest(path.suffix):
                self.db.unlink(missing_ok=True)
                self.assertEqual(load_companies(self.db, path), (2, 0, 0))
                day = date(2026, 12, 1)
                self.assertEqual(self.contents()[0], [
                    ("TS000001", "ALPHA TEST LTD", "Active", "Private", None, None,
                     "zz11zz", [], day, "ALPHA TEST LTD", "ZZ1 1ZZ"),
                    ("TS000002", "", "", "", None, None, None, [], day, "", None),
                ])
                self.assertEqual([p.name for p in self.db.parent.iterdir()],
                                 [self.db.name])

    # REQ-CH-024
    def test_zero_byte_database_counts_as_missing(self):
        self.db.parent.mkdir()
        self.db.touch()
        self.assertEqual(self.load(record()), (1, 0, 0))

    # REQ-CH-009: the CSV dialect, with LF and CRLF
    def test_dialect(self):
        body = ("\n" + record("TS000001", 'ALPHA, "TEST"\nLTD') + "\n"
                + record("TS000002", "Ŵ TEST LTD"))
        for eol in ("\n", "\r\n"):
            for bom in (b"", b"\xef\xbb\xbf"):
                with self.subTest(eol=eol, bom=bom):
                    path = self.write(body, eol=eol)
                    path.write_bytes(bom + path.read_bytes())
                    self.assertEqual(load_companies(self.db, path), (2, 0, 0))
                    self.assertEqual(
                        self.query("SELECT name FROM companies ORDER BY company_number"),
                        [(f'ALPHA, "TEST"{eol}LTD',), ("Ŵ TEST LTD",)])

    # REQ-CH-009 REQ-NFR-001: DuckDB's parallel scan rejects this valid file
    def test_quoted_line_break_on_a_scan_boundary(self):
        def size(text):
            return len(text.replace("\n", "\r\n").encode())

        boundary = 8_000_000
        filler = [record(f"TS{i:06}", "F" * 80) for i in range(1, 100_000)]
        count = (boundary - size(HEADER_LINE)) // size(filler[0]) - 1
        rest = boundary - size(HEADER_LINE) - count * size(filler[0])
        # The quoted name opens its row, so its line break lands on `boundary`.
        name = "A" * (rest - 1)
        body = "".join([*filler[:count], record("TS999999", name + "\nLTD"),
                        *filler[count:count + 100]])
        path = self.write(body, eol="\r\n")
        self.assertEqual(path.read_bytes()[boundary:boundary + 2], b"\r\n")
        self.assertEqual(load_companies(self.db, path), (count + 101, 0, 0))
        self.assertEqual(
            self.query("SELECT name FROM companies WHERE company_number = 'TS999999'"),
            [(name + "\r\nLTD",)])

    # REQ-CH-009
    def test_file_name_is_not_a_glob_pattern(self):
        self.load(record("TS000009"), "ab-2026-12-01.csv")
        for name in ("a*-2026-12-01.csv", "a?-2026-12-01.csv", "[a]b-2026-12-01.csv",
                     "it's-2026-12-01.csv", "x-2026-12-01.csv.gz"):
            with self.subTest(name):
                self.load(record("TS000001"), name)
                self.assertEqual(self.query("SELECT company_number FROM companies"),
                                 [("TS000001",)])

    # REQ-CH-010
    def test_company_number(self):
        for source, stored in ((" 1234 ", "00001234"), ("00001234", "00001234"),
                               ("ts000001", "TS000001"), ("123456789", "123456789"),
                               ("ts1", "TS1")):
            with self.subTest(source):
                self.assertEqual(self.one("company_number", number=source), stored)

    # REQ-CH-011
    def test_dates(self):
        for source, stored in (("03/04/2001", date(2001, 4, 3)), ("", None), ("  ", None),
                               (" 29/02/2000 ", date(2000, 2, 29)),
                               ("01/01/0001", date(1, 1, 1))):
            for column, name in (("incorporation_date", "IncorporationDate"),
                                 ("dissolution_date", "DissolutionDate")):
                with self.subTest(source, column=column):
                    self.assertEqual(self.one(column, **{name: source}), stored)

    # REQ-CH-012
    def test_sic_codes(self):
        for texts, codes in (
                (("62012 - One", "70229 - Two", "47110 - Three", "01110 - Four"),
                 ["62012", "70229", "47110", "01110"]),
                (("None Supplied", "", " 01110 - Late", ""), ["01110"]),
                (("None Supplied",), []), ((), [])):
            with self.subTest(texts):
                values = {f"SICCode.SicText_{i}": t for i, t in enumerate(texts, 1)}
                self.assertEqual(self.one("sic_codes", **values), codes)

    # REQ-CH-023
    def test_postcode_that_is_not_uk_is_kept_without_a_key(self):
        for postcode in ("99999", "ZZ1", "INVENTEDLAND", " "):
            with self.subTest(postcode):
                self.load(record(**{"RegAddress.PostCode": postcode}))
                self.assertEqual(self.query("SELECT postcode, postcode_key FROM companies"),
                                 [(postcode, None)])

    # REQ-CH-014 REQ-CH-016
    def test_reload_replaces_and_records_each_run(self):
        body = record("TS000001") + record("TS000002")
        self.load(body)
        self.load(body)
        companies, runs = self.contents()
        self.assertEqual(len(companies), 2)
        self.assertEqual([run[:6] for run in runs],
                         [("companies", NEW, date(2026, 12, 1), 2, 0, 0)] * 2)
        for run in runs:
            self.assertLessEqual(run[6], run[7])

    # REQ-CH-016
    def test_finish_is_never_before_start(self):
        start, earlier = datetime(2026, 12, 2, 10), datetime(2026, 12, 2, 9)
        with mock.patch.object(load, "_utc_now", side_effect=[start, earlier]):
            self.load(record())
        self.assertEqual(self.query("SELECT started_at, finished_at FROM load_runs"),
                         [(start, start)])

    # REQ-CH-015
    def test_newer_snapshot_replaces_everything(self):
        self.load(record("TS000001") + record("TS000002"), OLD)
        self.load(record("TS000002") + record("TS000003"))
        self.assertEqual(
            self.query("SELECT company_number, snapshot_date FROM companies ORDER BY 1"),
            [("TS000002", date(2026, 12, 1)), ("TS000003", date(2026, 12, 1))])

    # REQ-CH-022
    def test_older_snapshot_is_refused(self):
        self.load(record())
        self.assert_fails_unchanged(
            self.write(record("TS000008"), OLD),
            "snapshot 2026-11-01 is older than the loaded snapshot 2026-12-01")

    # REQ-CH-026
    def test_rows_without_a_number_are_rejected_and_counted(self):
        body = record("TS000001") + record("") + record("  ")
        self.assertEqual(self.load(body), (1, 2, 0))
        self.assertEqual(self.query('SELECT "rows", rejected_rows FROM load_runs'), [(1, 2)])
        self.assertEqual(self.query("SELECT company_number FROM companies"), [("TS000001",)])

    # REQ-CH-017
    def test_no_loadable_rows(self):
        self.load(record(), OLD)
        for body in ("", record("") + record(" ")):
            self.assert_fails_unchanged(self.write(body), "no loadable rows")

    # REQ-CH-017
    def test_file_problems(self):
        self.load(record(), OLD)
        missing = self.dir / "none-2026-12-01.csv"
        self.assert_fails_unchanged(missing, f"file not found: {missing}")
        self.assert_fails_unchanged(self.write(record(), "x.csv"),
                                    "no YYYY-MM-DD date in file name: x.csv")
        self.assert_fails_unchanged(self.write(b"", "x-2026-12-01.zip"), "corrupt zip")
        path = self.dir / NEW
        path.write_text(HEADER_LINE.replace(" CompanyNumber", "Other") + record())
        self.assert_fails_unchanged(path, "missing column CompanyNumber")

    # REQ-CH-027 REQ-CH-029
    def test_duplicate_after_normalisation(self):
        self.load(record(), OLD)
        body = record("1234", "VERMILION LTD") + record("00001234", "OTTER LTD")
        self.assert_fails_unchanged(self.write(body), "duplicate company number 00001234")

    # REQ-CH-017 REQ-CH-028 REQ-CH-029
    def test_bad_rows_are_reported_by_line_and_cause_only(self):
        self.load(record(), OLD)
        good = record("TS000777", "VERMILION")
        surplus = len(HEADER) - 2
        cases = [
            ("too few fields", b"OTTER,TS000777\n"),
            ("too many fields", b"OTTER,TS000777" + b"," * surplus + b",OTTER\n"),
            # DuckDB alone accepts these two (design section 7).
            ("too many fields", b"VERMILION, OTTER,TS000777" + b"," * surplus + b"\n"),
            ("malformed quoting", b'"OTTER" ,TS000777' + b"," * surplus + b"\n"),
            ("malformed quoting", b'"VERMILION"OTTER,TS000777' + b"," * surplus + b"\n"),
            ("unterminated quoted field", b'OTTER,TS000777,"VERMIL'),
            ("invalid UTF-8", b"OTTER\xff,TS000777" + b"," * surplus + b"\n"),
            ("invalid date in IncorporationDate",
             record("TS000777", "OTTER", IncorporationDate="31/02/2001").encode()),
            ("invalid date in DissolutionDate",
             record("TS000777", "OTTER", DissolutionDate="1/2/2001").encode()),
        ]
        for eol in ("\n", "\r\n"):
            for cause, row in cases:
                with self.subTest(cause, eol=eol, row=row):
                    self.assert_fails_unchanged(
                        self.write(good.encode() + row, eol=eol), f"line 3: {cause}")

    def no_row_check(self):
        """A row check that passes everything, to reach DuckDB's own checks."""
        passed = RowCheck(HEADER, 1, None, 0)
        return mock.patch.object(snapshot, "check_rows", return_value=passed)

    # REQ-CH-017 REQ-CH-029
    def test_duckdb_rejects_what_the_row_check_misses(self):
        self.load(record(), OLD)
        good = record("TS000777", "VERMILION").encode()
        rows = {
            "few": b"OTTER,TS000777\n",
            "date": record("TS000778", "OTTER", IncorporationDate="31/02/2001").encode(),
        }
        for label, row in rows.items():
            with self.subTest(label), self.no_row_check():
                error = self.assert_fails_unchanged(self.write(good + row))
                self.assertIsInstance(error, duckdb.Error)
                self.assertNotIsInstance(error, LinksError)

    # REQ-CH-029
    def test_printed_error_never_holds_row_content(self):
        from links.__main__ import main
        path = self.write(record("TS000777", "VERMILION").encode() + b"OTTER,TS000777\n")
        for patched in (False, True):
            out, err = io.StringIO(), io.StringIO()
            check = (self.no_row_check()
                     if patched else mock.patch.object(load, "_FEED", "companies"))
            with check, mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
                code = main(["load", "companies", "--file", str(path), "--db", str(self.db)])
            printed = out.getvalue() + err.getvalue()
            self.assertEqual(code, 1)
            self.assertTrue(err.getvalue().startswith("error: "))
            for secret in SECRETS:
                self.assertNotIn(secret, printed)

    # REQ-CH-017
    def test_failure_between_delete_and_commit_rolls_back(self):
        self.load(record("TS000001") + record("TS000002"), OLD)
        path = self.write(record("TS000003"))
        # The second clock reading happens after the DELETE and the INSERT.
        for error in (RuntimeError, KeyboardInterrupt):
            before = self.contents()
            with self.subTest(error), mock.patch.object(
                    load, "_utc_now", side_effect=[datetime(2026, 12, 2), error]) as clock:
                with self.assertRaises(error):
                    load_companies(self.db, path)
                self.assertEqual(clock.call_count, 2)
                self.assertEqual(self.contents(), before)

    # REQ-CH-016
    def test_close_error_after_commit_is_not_a_failed_load(self):
        real = load.connect

        class FailingClose:
            def __init__(self, path):
                self.con = real(path)

            def execute(self, *args):
                return self.con.execute(*args)

            def close(self):
                self.con.close()
                raise duckdb.IOException("checkpoint")

        with mock.patch.object(load, "connect", FailingClose):
            self.assertEqual(self.load(record()), (1, 0, 0))
        self.assertEqual(self.query("SELECT count(*) FROM companies"), [(1,)])

    # REQ-CH-030 REQ-CH-016: loaded, counted and recorded, from CSV and zip
    def test_split_record_is_joined(self):
        body = (split(record("TS000001", CompanyStatus="Active"))
                + record("TS000002") + split(record("")))
        for eol in ("\n", "\r\n"):
            for path in self.both(body, eol):
                with self.subTest(path.suffix, eol=eol):
                    source = path.read_bytes()
                    self.db.unlink(missing_ok=True)
                    # The joined row with no company number is rejected.
                    self.assertEqual(load_companies(self.db, path), (2, 1, 2))
                    self.assertEqual(
                        self.query("SELECT company_number, status FROM companies "
                                   "ORDER BY 1"),
                        [("TS000001", "Active"), ("TS000002", "")])
                    self.assertEqual(
                        self.query('SELECT source_file, "rows", rejected_rows, '
                                   "repaired_rows FROM load_runs"),
                        [(path.name, 2, 1, 2)])
                    self.assertEqual(path.read_bytes(), source)
                    self.assert_no_work_left()

    # REQ-CH-031: empty lines, before the header too, through DuckDB
    def test_empty_lines_are_ignored(self):
        body = "\n" + record("TS000001") + "\n\n" + record("TS000002") + "\n\n"
        for eol in ("\n", "\r\n"):
            for lead in (0, 1, 3):
                for bom in (b"", b"\xef\xbb\xbf"):
                    for path in self.both(body, eol, bom + eol.encode() * lead):
                        with self.subTest(path.suffix, eol=eol, lead=lead, bom=bom):
                            self.db.unlink(missing_ok=True)
                            self.assertEqual(load_companies(self.db, path), (2, 0, 0))
                            self.assertEqual(
                                self.query("SELECT company_number FROM companies "
                                           "ORDER BY 1"),
                                [("TS000001",), ("TS000002",)])

    # REQ-CH-028 REQ-CH-031: line numbers count the source file's empty lines
    def test_line_after_empty_lines_and_a_split(self):
        self.load(record(), OLD)
        body = "\n" + split(record("TS000001")) + "OTTER,TS000777\n"
        for eol in ("\n", "\r\n"):
            for path in self.both(body, eol):
                with self.subTest(path.suffix, eol=eol):
                    source = path.read_bytes()
                    self.assert_fails_unchanged(path, "line 5: too few fields")
                    self.assertEqual(path.read_bytes(), source)
            with self.subTest("lead", eol=eol):
                path = self.write("OTTER,TS000777\n", eol=eol)
                path.write_bytes(eol.encode() * 2 + path.read_bytes())
                self.assert_fails_unchanged(path, "line 4: too few fields")

    # REQ-CH-017 REQ-CH-030: a failure after the repaired copy was written
    def test_failure_after_a_repair_changes_nothing(self):
        self.load(record(), OLD)
        body = split(record("TS000001")) + record("TS000001")
        for path in self.both(body, "\n"):
            with self.subTest(path.suffix):
                source = path.read_bytes()
                self.assert_fails_unchanged(path, "duplicate company number TS000001")
                self.assertEqual(path.read_bytes(), source)

    def both(self, body, eol, prefix=b""):
        """The snapshot as a plain CSV and as a zip."""
        path = self.write(body, eol=eol)
        path.write_bytes(prefix + path.read_bytes())
        zipped = path.with_suffix(".zip")
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("member.csv", path.read_bytes())
        return path, zipped

    def assert_no_work_left(self):
        self.assertEqual([p.name for p in self.db.parent.iterdir()], [self.db.name])


def split(row, tail=3):
    """A record broken before its last `tail` fields (design 4.5)."""
    fields = row.rstrip("\n").split(",")
    return ",".join(fields[:-tail]) + "\n," + ",".join(fields[-tail:]) + "\n"


if __name__ == "__main__":
    unittest.main()
