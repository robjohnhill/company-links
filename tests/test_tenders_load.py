import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

import duckdb

from links.contracts import load as contracts_load
from links.db import connect
from links.errors import LinksError
from links.tenders import load
from links.tenders.load import load_tenders

DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
T1, T2, T3 = (f"2026-12-0{n}T09:00:00Z" for n in (1, 2, 3))
BASE = "http://127.0.0.1:1"
TABLES = ("contracts", "contract_suppliers", "supplier_company_links", "load_runs",
          "companies")


def release(ocid="O1", release_id="R1", when=T1, award_id="A1", amount=100,
            suppliers=("S1",), status="active", lots=("2", "1")):
    """One release with one award. A supplier None has no id and no party."""
    return {
        "ocid": ocid, "id": release_id, "date": when,
        "tender": {"title": "Invented cleaning"},
        "buyer": {"name": "Invented Council"},
        "parties": [{"id": s, "name": f"The Invented & {s} Limited",
                     "roles": ["supplier"],
                     "address": {"streetAddress": "1 Invented Road, zz1 1zz"},
                     "contactPoint": {"name": "Invented Person"},
                     "identifier": {"scheme": "GB-COH", "id": "1234"}}
                    for s in suppliers if s],
        "awards": [{"id": award_id, "status": status, "relatedLots": list(lots),
                    "suppliers": [{"id": s} if s else {"name": "Invented Ghost Ltd"}
                                  for s in suppliers]}],
        "contracts": [{"id": "C1", "awardID": award_id, "dateSigned": T1,
                       "value": {"amount": amount, "currency": "GBP"}}],
    }


class LoadTendersTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "new" / "links.duckdb"

    def load(self, *releases):
        with mock.patch.object(load, "fetch_releases",
                               return_value=iter(releases)) as fetch:
            result = load_tenders(self.path, BASE, DAY1, DAY2)
        fetch.assert_called_once_with(BASE, DAY1, DAY2)
        return result

    def load_contracts(self, *releases):
        with mock.patch.object(contracts_load, "fetch_releases",
                               return_value=iter(releases)):
            return contracts_load.load_contracts(self.path, BASE, DAY1, DAY2)

    def query(self, sql):
        con = connect(self.path)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def dump(self, where="true", tables=TABLES):
        return {t: sorted(self.query(f"SELECT * FROM {t} WHERE {where}"), key=repr)
                for t in tables}

    def awards(self):
        return self.query(
            "SELECT award_id, release_id, value_amount::INT FROM contracts ORDER BY ALL")

    def last_run(self):
        return self.query(
            'SELECT "rows", rejected_rows, suppliers_without_id, unsuccessful_awards, '
            "republished_awards FROM load_runs ORDER BY finished_at DESC LIMIT 1")[0]

    # REQ-FTS-009, REQ-FTS-016, REQ-FTS-034
    def test_stores_award_and_supplier_in_a_new_database(self):
        self.assertEqual(self.load(release(amount=Decimal("12500.50"))), (1, 1, 0, 0))
        self.assertEqual(self.query("SELECT * FROM contracts"), [(
            "O1", "A1", "R1", datetime(2026, 12, 1, 9), "Invented cleaning",
            "Invented Council", "active", DAY1, Decimal("12500.50"), "GBP",
            "Find a Tender", '["1","2"]')])
        self.assertEqual(self.query("SELECT * FROM contract_suppliers"), [(
            "O1", "A1", "S1", "The Invented & S1 Limited", "zz1 1zz", "GB-COH", "1234",
            "00001234", "INVENTED AND S1 LTD", "ZZ1 1ZZ", "Find a Tender")])

    # REQ-FTS-019, REQ-FTS-020
    def test_returned_counts_and_the_recorded_run(self):
        result = self.load(
            release(suppliers=(None, "S1", None)),
            release("O2", award_id=None), release(ocid=None),
            release("O3", status="unsuccessful", suppliers=(None,)),
            release("O4"), release("O4", "R2", T2, award_id="A2"))
        self.assertEqual(result, (2, 4, 2, 1))
        self.assertEqual(self.query(
            'SELECT feed, source_file, snapshot_date, "rows", rejected_rows, '
            "repaired_rows, suppliers_without_id, unsuccessful_awards, "
            "republished_awards, started_at <= finished_at FROM load_runs"),
            [("tenders", "2026-12-01..2026-12-02", DAY2, 2, 2, 0, 2, 1, 1, True)])
        for table in TABLES[:3]:
            self.assertEqual(
                self.query(f"SELECT DISTINCT ocid, award_id FROM {table} ORDER BY ALL"),
                [("O1", "A1"), ("O4", "A2")])

    # REQ-FTS-019, REQ-FTS-022
    def test_empty_result_is_recorded_and_relinks_earlier_suppliers(self):
        self.load(release())
        self.query("INSERT INTO companies (company_number, status, snapshot_date) "
                   "VALUES ('00001234', 'Active', DATE '2026-12-01')")
        self.assertEqual(self.load(), (0, 0, 0, 0))
        self.assertEqual(
            self.query("SELECT company_number, method FROM supplier_company_links"),
            [("00001234", "company_number")])
        self.assertEqual(self.last_run(), (0, 0, 0, 0, 0))

    # REQ-FTS-011, REQ-NFR-007: also with the rows in several batches
    def test_reload_replaces_without_duplicates(self):
        releases = [release(f"O{n}", amount=n, suppliers=("S1", "S2")) for n in range(5)]
        with mock.patch("links.db._BATCH", 2):
            self.assertEqual(self.load(*releases), (5, 10, 0, 0))
            before = self.dump()
            self.assertEqual(self.load(*releases), (5, 10, 0, 0))
        after = self.dump()
        for table in TABLES[:3]:
            self.assertEqual(after[table], before[table])
        self.assertEqual(len(after["supplier_company_links"]), 10)
        self.assertEqual(len(after["load_runs"]), 2)

    # REQ-FTS-010, REQ-FTS-011
    def test_best_release_wins_in_any_order(self):
        low = release(amount=100, suppliers=("S1", "S2"))
        high = release(release_id="R2", when=T2, amount=200)
        for runs in ([[low, high]], [[high, low]], [[low], [high]], [[high], [low]]):
            with self.subTest(runs=[[r["id"] for r in run] for run in runs]):
                self.path.unlink(missing_ok=True)
                for run in runs:
                    self.assertEqual(self.load(*run)[0], 1)
                self.assertEqual(self.awards(), [("A1", "R2", 200)])
                for table in TABLES[1:3]:
                    self.assertEqual(self.query(f"SELECT supplier_id FROM {table}"),
                                     [("S1",)])

    # REQ-FTS-019, REQ-FTS-020: an outranked award is counted but writes no supplier
    def test_skipped_older_award_counts_in_rows_only(self):
        self.load(release(release_id="R2", when=T2, amount=200))
        self.assertEqual(self.load(release(suppliers=(None,))), (1, 0, 0, 0))
        self.assertEqual(self.last_run(), (1, 0, 0, 0, 0))

    # REQ-FTS-015, REQ-FTS-019
    def test_later_unsuccessful_release_removes_the_stored_award(self):
        self.load(release(), release("O2"))
        result = self.load(release(release_id="R2", when=T2, status="unsuccessful"))
        self.assertEqual(result, (0, 0, 0, 0))
        self.assertEqual(self.last_run(), (0, 0, 0, 1, 0))
        for table in TABLES[:3]:
            self.assertEqual(self.query(f"SELECT ocid FROM {table}"), [("O2",)])

    # REQ-FTS-032: content read back from the database equals parsed content
    def test_republication_across_loads_in_any_order(self):
        cases = {
            "all fields": {"amount": Decimal("100.5")},
            "no value": {"amount": None},
            "no supplier": {"suppliers": ()},
            "supplier without id": {"suppliers": (None,)},
            "no lots": {"lots": ()},
        }
        for name, fields in cases.items():
            old = release(**fields)
            new = release(release_id="R2", when=T2, award_id="A2", **fields)
            written = len(fields.get("suppliers", ("S1",)))
            for first, second, expected in ((old, new, (1, written, 0, 1)),
                                            (new, old, (0, 0, 0, 1))):
                with self.subTest(name, first=first["id"]):
                    self.path.unlink(missing_ok=True)
                    self.load(first)
                    self.assertEqual(self.load(second), expected)
                    self.assertEqual(
                        self.query("SELECT award_id FROM contracts"), [("A2",)])
                    for table in TABLES[1:3]:
                        self.assertEqual(
                            self.query(f"SELECT award_id FROM {table}"),
                            [("A2",)] * written)

    # REQ-FTS-032: names are compared by name_key, else by name, else as empty
    def test_supplier_names(self):
        names = load._supplier_names([
            ("O", "A", "KEY", "Name"), ("O", "A", "", "???"), ("O", "A", None, None)])
        self.assertEqual(names["O", "A"], {"KEY", "???", ""})
        self.assertEqual(names["O", "B"], frozenset())

    # REQ-FTS-032: a different value is a different award
    def test_different_content_is_kept(self):
        self.load(release())
        self.load(release(release_id="R2", when=T2, award_id="A2", amount=101))
        self.assertEqual(self.awards(), [("A1", "R1", 100), ("A2", "R2", 101)])

    # REQ-FTS-011, REQ-FTS-022: in both directions
    def test_contracts_finder_award_of_the_same_key_is_untouched(self):
        finder = release(release_id="R9", when=T3, amount=900, suppliers=("F1", "F2"))
        self.load_contracts(finder)
        where, tables = "source = 'Contracts Finder'", TABLES[:2]
        before = self.dump(where, tables)
        self.assertEqual(self.load(release()), (1, 1, 0, 0))
        self.assertEqual(
            self.load(release(release_id="R2", when=T2, award_id="A2")), (1, 1, 0, 1))
        self.assertEqual(self.dump(where, tables), before)
        self.assertEqual(
            self.query("SELECT count(*) FROM supplier_company_links"), [(3,)])

        where = "source = 'Find a Tender'"
        before = self.dump(where, tables)
        self.load_contracts(release(release_id="R9", when=T3, award_id="A2"))
        self.assertEqual(self.dump(where, tables), before)

    # REQ-FTS-007
    def test_fetch_failure_changes_nothing(self):
        self.load(release())
        before = self.dump()

        def fetch(*args):
            yield release("O2")
            raise LinksError("request failed with HTTP 404")

        with mock.patch.object(load, "fetch_releases", fetch):
            with self.assertRaisesRegex(LinksError, "HTTP 404"):
                load_tenders(self.path, BASE, DAY1, DAY2)
        self.assertEqual(self.dump(), before)

    # REQ-FTS-007: stored rows are already deleted when these steps fail
    def test_write_failure_rolls_everything_back(self):
        self.load(release())
        before = self.dump()
        newer = release(release_id="R2", when=T2, amount=200, suppliers=("S2",))
        real_insert, real_rebuild = load.insert_rows, load.rebuild_links

        def fail_on_contracts(con, table, *args, **kwargs):
            if table == "contracts":
                raise duckdb.Error("disk full")
            real_insert(con, table, *args, **kwargs)

        def fail_after_linking(con):
            real_rebuild(con)
            raise KeyboardInterrupt

        for name, fake, error in (
            ("insert_rows", fail_on_contracts, duckdb.Error),
            ("rebuild_links", fail_after_linking, KeyboardInterrupt),
        ):
            with self.subTest(name):
                with mock.patch.object(load, name, fake), self.assertRaises(error):
                    self.load(newer)
                self.assertEqual(self.dump(), before)

    # REQ-FTS-007
    def test_bad_database_fails_before_any_request(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"not a database" * 1000)
        with mock.patch.object(load, "fetch_releases") as fetch:
            with self.assertRaises(duckdb.Error):
                load_tenders(self.path, BASE, DAY1, DAY2)
        fetch.assert_not_called()

    # Design 4.5: the database is closed while fetching
    def test_database_is_closed_while_fetching(self):
        def fetch(*args):
            # DuckDB refuses a second configuration while a connection is open.
            duckdb.connect(str(self.path), read_only=True).close()
            yield release()

        with mock.patch.object(load, "fetch_releases", fetch):
            self.assertEqual(load_tenders(self.path, BASE, DAY1, DAY2), (1, 1, 0, 0))


if __name__ == "__main__":
    unittest.main()
