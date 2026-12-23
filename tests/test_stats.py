import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from links.db import connect, init_schema
from links.stats import stats_lines


class StatsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "links.duckdb"

    def fill(self, statuses, runs=()):
        con = connect(self.path)
        try:
            init_schema(con)
            for i, status in enumerate(statuses, 1):
                con.execute(
                    "INSERT INTO companies (company_number, name, status, postcode, "
                    "snapshot_date) VALUES (?, 'ALPHA TEST LTD', ?, 'ZZ1 1ZZ', ?)",
                    [f"TS{i:06d}", status, date(2026, 12, 1)])
            for finished, rejected in runs:
                con.execute(
                    "INSERT INTO load_runs (feed, rejected_rows, finished_at) "
                    "VALUES ('companies', ?, ?)", [rejected, finished])
        finally:
            con.close()

    # REQ-CH-021
    def test_counts_by_status_then_date_and_rejected(self):
        self.fill(["Liquidation", "Active", "", "Active"],
                  [(datetime(2026, 12, 2), 2)])
        self.assertEqual(stats_lines(self.path), [
            "(none): 1",
            "Active: 2",
            "Liquidation: 1",
            "Latest snapshot: 2026-12-01",
            "Rejected rows: 2",
            "Repaired rows: 0",
        ])

    # REQ-CH-021
    def test_rejected_rows_come_from_latest_finished_load(self):
        self.fill(["Active"], [(datetime(2026, 12, 3), 7), (datetime(2026, 12, 2), 1)])
        self.assertEqual(stats_lines(self.path)[-2], "Rejected rows: 7")

    # REQ-CH-021 REQ-CH-030
    def test_repaired_rows_come_from_latest_finished_load(self):
        self.fill(["Active"])
        con = connect(self.path)
        con.execute("INSERT INTO load_runs (rejected_rows, repaired_rows, finished_at) "
                    "VALUES (0, 9, '2026-12-02'), (4, 3, '2026-12-03')")
        con.close()
        self.assertEqual(stats_lines(self.path)[-2:],
                         ["Rejected rows: 4", "Repaired rows: 3"])

    # REQ-CH-025
    def test_missing_database_creates_nothing(self):
        path = self.dir / "missing" / "links.duckdb"
        self.assertEqual(stats_lines(path), ["no snapshot loaded"])
        self.assertFalse(path.parent.exists())

    # REQ-CH-025
    def test_zero_byte_file_is_left_alone(self):
        self.path.touch()
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(list(self.dir.iterdir()), [self.path])

    # REQ-CH-025
    def test_database_without_schema(self):
        connect(self.path).close()
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])
        con = connect(self.path, read_only=True)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SHOW TABLES").fetchall(), [])

    # REQ-CH-025
    def test_initialised_but_nothing_loaded(self):
        self.fill([])
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])


if __name__ == "__main__":
    unittest.main()
