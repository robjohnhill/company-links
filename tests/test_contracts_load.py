import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

import duckdb

from links.contracts import load
from links.contracts.load import load_contracts
from links.db import connect, init_schema
from links.errors import LinksError

DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
BASE = "http://127.0.0.1:1"
TABLES = ("contracts", "contract_suppliers", "supplier_company_links", "load_runs",
          "companies")


def release(ocid="O1", release_id="R1", when="2026-12-01T09:00:00Z", award_id="A1",
            amount=100, suppliers=("S1",)):
    """One release with one award. A supplier None has no id and no party."""
    return {
        "ocid": ocid, "id": release_id, "date": when,
        "tender": {"title": "Invented cleaning"},
        "buyer": {"name": "Invented Council"},
        "parties": [{"id": s, "name": f"The Invented & {s} Limited",
                     "roles": ["supplier"], "address": {"postalCode": "zz11zz"},
                     "identifier": {"scheme": "GB-COH", "id": "1234"}}
                    for s in suppliers if s],
        "awards": [{"id": award_id, "status": "active", "date": "2026-11-20T00:00:00Z",
                    "value": {"amount": amount, "currency": "GBP"},
                    "suppliers": [{"id": s} if s else {"name": "Invented Ghost Ltd"}
                                  for s in suppliers]}],
    }


class LoadContractsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "new" / "links.duckdb"

    def load(self, *releases):
        with mock.patch.object(load, "fetch_releases",
                               return_value=iter(releases)) as fetch:
            result = load_contracts(self.path, BASE, DAY1, DAY2)
        fetch.assert_called_once_with(BASE, DAY1, DAY2)
        return result

    def query(self, sql):
        con = connect(self.path)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def dump(self):
        return {t: sorted(self.query(f"SELECT * FROM {t}"), key=repr) for t in TABLES}

    def amounts(self):
        return sorted(int(v) for (v,) in self.query("SELECT value_amount FROM contracts"))

    # REQ-CON-010, REQ-CON-011, REQ-CON-014, REQ-CON-019
    def test_stores_award_and_supplier_in_a_new_database(self):
        self.assertEqual(self.load(release(amount=Decimal("12500.50"))), (1, 1, 0))
        self.assertEqual(self.query("SELECT * FROM contracts"), [(
            "O1", "A1", "R1", datetime(2026, 12, 1, 9), "Invented cleaning",
            "Invented Council", "active", date(2026, 11, 20), Decimal("12500.50"), "GBP",
            "Contracts Finder", None)])
        self.assertEqual(self.query("SELECT * FROM contract_suppliers"), [(
            "O1", "A1", "S1", "The Invented & S1 Limited", "zz11zz", "GB-COH", "1234",
            "00001234", "INVENTED AND S1 LTD", "ZZ1 1ZZ", "Contracts Finder")])

    # REQ-CON-010, REQ-CON-011: absent values, and amounts of different sizes
    def test_nulls_and_mixed_amounts(self):
        bare = {"ocid": "O0", "awards": [{"id": "A0", "suppliers": [{"id": "S"}]}]}
        self.load(bare,
                  release("O1", amount=Decimal("9999999999999999.99")),
                  release("O2", amount=Decimal("-0.01")),
                  release("O3", amount=Decimal("1E+3")))
        self.assertEqual(
            self.query("SELECT value_amount FROM contracts ORDER BY ocid"),
            [(None,), (Decimal("9999999999999999.99"),), (Decimal("-0.01"),),
             (Decimal("1000.00"),)])
        self.assertEqual(self.query("SELECT * FROM contracts WHERE ocid = 'O0'"),
                         [("O0", "A0") + (None,) * 8 + ("Contracts Finder", None)])
        self.assertEqual(
            self.query("SELECT * FROM contract_suppliers WHERE ocid = 'O0'"),
            [("O0", "A0", "S") + (None,) * 7 + ("Contracts Finder",)])

    # REQ-CON-011, REQ-NFR-003: columns stay aligned over several batches
    def test_batches(self):
        with mock.patch("links.db._BATCH", 2):
            result = self.load(*(release(f"O{n}", amount=n, suppliers=("S1", "S2"))
                                 for n in range(5)))
        self.assertEqual(result, (5, 10, 0))
        self.assertEqual(
            self.query("SELECT ocid, value_amount::INT FROM contracts ORDER BY ocid"),
            [(f"O{n}", n) for n in range(5)])
        self.assertEqual(
            self.query("SELECT ocid, supplier_id FROM contract_suppliers ORDER BY ALL"),
            [(f"O{n}", s) for n in range(5) for s in ("S1", "S2")])

    # REQ-CON-015, REQ-CON-020
    def test_reload_replaces_without_duplicates(self):
        releases = [release("O1", suppliers=("S1", "S2")), release("O2")]
        self.load(*releases)
        before = self.dump()
        self.assertEqual(self.load(*releases), (2, 3, 0))
        after = self.dump()
        for table in TABLES[:3]:
            self.assertEqual(after[table], before[table])
        self.assertEqual(len(after["load_runs"]), 2)

    # REQ-CON-015: awards sharing only the ocid or only the award id are kept
    def test_newer_release_replaces_only_its_award(self):
        self.load(release(suppliers=("S1", "S2")), release("O2"),
                  release(award_id="A2"))
        self.load(release(release_id="R2", when="2026-12-02T09:00:00Z", amount=200))
        self.assertEqual(
            self.query("SELECT ocid, award_id, value_amount::INT FROM contracts "
                       "ORDER BY ALL"),
            [("O1", "A1", 200), ("O1", "A2", 100), ("O2", "A1", 100)])
        for table in ("contract_suppliers", "supplier_company_links"):
            self.assertEqual(
                self.query(f"SELECT ocid, award_id, supplier_id FROM {table} ORDER BY ALL"),
                [("O1", "A1", "S1"), ("O1", "A2", "S1"), ("O2", "A1", "S1")])

    # REQ-CON-016 (with REQ-CON-032 and REQ-CON-033)
    def test_best_release_wins_in_any_order(self):
        early, late = "2026-12-01T09:00:00Z", "2026-12-01T17:00:00Z"
        cases = {
            "timestamp": (("R9", early), ("R1", late)),
            "no date": (("R9", None), ("R1", early)),
            "id": (("R1", early), ("R2", early)),
            "id without dates": (("R1", None), ("R2", None)),
            "no id": ((None, early), ("R1", early)),
        }
        for name, (loser, winner) in cases.items():
            low = release(release_id=loser[0], when=loser[1], amount=100)
            high = release(release_id=winner[0], when=winner[1], amount=200)
            for order, runs in {
                "one result, best last": [[low, high]],
                "one result, best first": [[high, low]],
                "two runs, best last": [[low], [high]],
                "two runs, best first": [[high], [low]],
            }.items():
                with self.subTest(name, order=order):
                    self.path.unlink(missing_ok=True)
                    for run in runs:
                        self.assertEqual(self.load(*run)[0], 1)
                    self.assertEqual(self.amounts(), [200])

    # REQ-CON-016, REQ-CON-018, REQ-CON-027, REQ-CON-031
    def test_skipped_older_award_counts_in_rows_only(self):
        self.load(release(when="2026-12-02T09:00:00Z", amount=200))
        result = self.load(release(suppliers=("S1", None)),
                           release("O2", suppliers=("S1", None)))
        self.assertEqual(result, (2, 2, 0))
        self.assertEqual(
            self.query('SELECT "rows", suppliers_without_id FROM load_runs '
                       "ORDER BY finished_at DESC LIMIT 1"), [(2, 1)])
        self.assertEqual(self.amounts(), [100, 200])

    # REQ-CON-017, REQ-CON-018, REQ-CON-031
    def test_rejected_awards_and_the_recorded_run(self):
        result = self.load(release(suppliers=(None, "S1", None)),
                           release("O2", award_id=None), release(ocid=None))
        self.assertEqual(result, (1, 3, 2))
        self.assertEqual(self.query(
            'SELECT feed, source_file, snapshot_date, "rows", rejected_rows, '
            "repaired_rows, suppliers_without_id, started_at <= finished_at FROM load_runs"),
            [("contracts", "2026-12-01..2026-12-02", DAY2, 1, 2, 0, 2, True)])

    # REQ-CON-018, REQ-CON-020
    def test_empty_result_is_recorded_and_relinks_earlier_suppliers(self):
        self.load(release())
        self.assertEqual(self.query("SELECT method FROM supplier_company_links"),
                         [("unmatched",)])
        self.query("INSERT INTO companies (company_number, status, snapshot_date) "
                   "VALUES ('00001234', 'Active', DATE '2026-12-01')")
        self.assertEqual(self.load(), (0, 0, 0))
        self.assertEqual(
            self.query("SELECT company_number, method FROM supplier_company_links"),
            [("00001234", "company_number")])
        self.assertEqual(self.query('SELECT "rows" FROM load_runs ORDER BY "rows"'),
                         [(0,), (1,)])

    # REQ-CON-019, REQ-CON-034
    def test_upgrades_an_earlier_database(self):
        con = connect(self.path)
        init_schema(con)
        for table in TABLES[:3]:
            con.execute(f"DROP TABLE {table}")
        con.execute("ALTER TABLE load_runs DROP COLUMN suppliers_without_id")
        con.execute("INSERT INTO load_runs (feed) VALUES ('companies')")
        con.execute("INSERT INTO companies (company_number) VALUES ('TS000001')")
        con.close()
        self.load(release())
        self.assertEqual(self.query("SELECT count(*) FROM companies"), [(1,)])
        self.assertEqual(
            self.query("SELECT feed, suppliers_without_id FROM load_runs ORDER BY feed"),
            [("companies", 0), ("contracts", 0)])

    # REQ-FTS-025, REQ-CON-001: the same key in another source is a different award
    def test_find_a_tender_award_of_the_same_key_is_left_alone(self):
        con = connect(self.path)
        init_schema(con)
        con.execute(
            "INSERT INTO contracts (ocid, award_id, release_id, release_date, source) "
            "VALUES ('O1', 'A1', 'R9', TIMESTAMP '2027-01-01 00:00:00', 'Find a Tender')")
        con.execute("INSERT INTO contract_suppliers (ocid, award_id, supplier_id, source) "
                    "VALUES ('O1', 'A1', 'F1', 'Find a Tender')")
        con.close()

        def tender_rows():
            return [self.query(f"SELECT * FROM {table} WHERE source = 'Find a Tender'")
                    for table in ("contracts", "contract_suppliers")]

        before = tender_rows()
        # The later-ranked Find a Tender release does not hold back this load.
        self.assertEqual(self.load(release()), (1, 1, 0))
        # A reload replaces only the Contracts Finder rows.
        self.assertEqual(self.load(release()), (1, 1, 0))
        self.assertEqual(tender_rows(), before)
        for table in ("contracts", "contract_suppliers"):
            with self.subTest(table=table):
                self.assertEqual(self.query(
                    f"SELECT source, count(*) FROM {table} GROUP BY ALL ORDER BY ALL"),
                    [("Contracts Finder", 1), ("Find a Tender", 1)])

    # REQ-CON-008
    def test_fetch_failure_changes_nothing(self):
        self.load(release())
        before = self.dump()

        def fetch(*args):
            yield release("O2")
            raise LinksError("request failed with HTTP 404")

        with mock.patch.object(load, "fetch_releases", fetch):
            with self.assertRaisesRegex(LinksError, "HTTP 404"):
                load_contracts(self.path, BASE, DAY1, DAY2)
        self.assertEqual(self.dump(), before)

    # REQ-CON-008: stored rows are already deleted when these steps fail
    def test_write_failure_rolls_everything_back(self):
        self.load(release())
        before = self.dump()
        newer = release(when="2026-12-02T09:00:00Z", amount=200, suppliers=("S2",))
        real_insert, real_rebuild = load.insert_rows, load.rebuild_links

        def fail_on_suppliers(con, table, *args, **kwargs):
            if table == "contract_suppliers":
                raise duckdb.Error("disk full")
            real_insert(con, table, *args, **kwargs)

        def fail_after_linking(con):
            real_rebuild(con)
            raise KeyboardInterrupt

        for name, fake, error in (
            ("insert_rows", fail_on_suppliers, duckdb.Error),
            ("rebuild_links", fail_after_linking, KeyboardInterrupt),
        ):
            with self.subTest(name):
                with mock.patch.object(load, name, fake), self.assertRaises(error):
                    self.load(newer)
                self.assertEqual(self.dump(), before)

    # REQ-CON-008
    def test_bad_database_fails_before_any_request(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"not a database" * 1000)
        with mock.patch.object(load, "fetch_releases") as fetch:
            with self.assertRaises(duckdb.Error):
                load_contracts(self.path, BASE, DAY1, DAY2)
        fetch.assert_not_called()

    # Design 4.4: the database is closed while fetching
    def test_database_is_closed_while_fetching(self):
        def fetch(*args):
            # DuckDB refuses a second configuration while a connection is open.
            duckdb.connect(str(self.path), read_only=True).close()
            yield release()

        with mock.patch.object(load, "fetch_releases", fetch):
            self.assertEqual(load_contracts(self.path, BASE, DAY1, DAY2), (1, 1, 0))


if __name__ == "__main__":
    unittest.main()
