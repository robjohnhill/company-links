"""Unit tests for the response cache. Invented identifiers only."""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from links.disqualified import cache
from links.disqualified.cache import Entry, ResponseCache

BASE = "http://127.0.0.1:9"
NOW = datetime(2026, 12, 23, 12, 0, 0)
BODY = {"total_results": 0, "items": []}


class CacheTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.raw = Path(temporary.name) / "raw"
        clock = mock.patch.object(cache, "_now", return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def make(self, max_age=30, base=BASE, started_at=NOW):
        return ResponseCache(self.raw, base, max_age, started_at)

    def files(self):
        return sorted(p for p in self.raw.rglob("*") if p.is_file())

    def put_aged(self, age, ident="TS000001", kind="officers", base=BASE):
        self.clock.return_value = NOW - age
        self.make(base=base).put(kind, ident, 0, 200, BODY)
        self.clock.return_value = NOW

    def purge(self, store):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            store.purge()
        return errors.getvalue()

    # REQ-DISQ-010
    def test_put_then_get_each_status_and_page(self):
        store = self.make()
        written = store.put("officers", "TS000001", 0, 200, BODY)
        store.put("officers", "TS000001", 100, 404, None)
        self.assertEqual(written, Entry(200, BODY, NOW))
        self.assertEqual(store.get("officers", "TS000001"), written)
        self.assertEqual(store.get("officers", "TS000001", 100),
                         Entry(404, None, NOW))
        self.assertIsNone(store.get("officers", "TS000001", 200))
        self.assertIsNone(store.get("search", "TS000001"))
        self.assertIsNone(self.make(base="http://localhost:9").get(
            "officers", "TS000001"))

    # REQ-DISQ-010
    def test_failed_write_leaves_no_file(self):
        with self.assertRaises(TypeError):
            self.make().put("details", "DQ1", 0, 200, {"x": object()})
        self.assertEqual(self.files(), [])

    # REQ-DISQ-004, REQ-NFR-005
    def test_paths_are_hashed_and_only_the_given_body_is_stored(self):
        self.make().put("search", "ALEX QUINN SAMPLE", 0, 200, BODY)
        digest = hashlib.sha256(b"ALEX QUINN SAMPLE").hexdigest()
        expected = (self.raw / "companies-house" / "v1"
                    / hashlib.sha256(BASE.encode()).hexdigest() / "search"
                    / digest[:2] / f"{digest}-0.json")
        self.assertEqual(self.files(), [expected])
        self.assertEqual(json.loads(expected.read_text()), {
            "cached_at": NOW.isoformat(), "status": 200, "body": BODY})

    # REQ-DISQ-011
    def test_age_just_inside_and_outside_the_limit(self):
        self.put_aged(timedelta(days=30), "TS000001")
        self.put_aged(timedelta(days=30, seconds=1), "TS000002")
        self.assertIsNotNone(self.make().get("officers", "TS000001"))
        self.assertIsNone(self.make().get("officers", "TS000002"))

    # REQ-DISQ-011
    def test_max_age_zero_uses_nothing(self):
        store = self.make(max_age=0)
        store.put("officers", "TS000001", 0, 200, BODY)
        self.assertIsNone(store.get("officers", "TS000001"))

    # REQ-DISQ-011, REQ-DISQ-049
    def test_corrupt_entry_is_absent_and_purged(self):
        store = self.make()
        for text in ("{", "[]", '{"status": 200}', "\udcff",
                     '{"cached_at": 1, "status": 200, "body": {}}',
                     f'{{"cached_at": "{NOW.isoformat()}", "status": 500, '
                     '"body": {}}'):
            with self.subTest(text=text):
                store.put("details", "DQ1", 0, 200, BODY)
                # "\udcff" becomes bytes that are not valid UTF-8
                self.files()[0].write_bytes(
                    text.encode("utf-8", "surrogatepass"))
                self.assertIsNone(store.get("details", "DQ1"))
                self.assertEqual(self.purge(store), "")
                self.assertEqual(self.files(), [])

    # REQ-DISQ-054
    def test_discard_removes_every_page_of_one_list_only(self):
        store = self.make()
        store.put("officers", "TS000001", 0, 200, BODY)
        store.put("officers", "TS000001", 100, 200, BODY)
        store.put("officers", "TS000002", 0, 200, BODY)
        store.discard("officers", "TS000001")
        store.discard("search", "NEVER CACHED")
        self.assertEqual(len(self.files()), 1)
        self.assertIsNotNone(store.get("officers", "TS000002"))

    # REQ-DISQ-049
    def test_purge_deletes_old_entries_of_all_kinds_and_base_urls(self):
        old = timedelta(days=30, seconds=1)
        for kind in cache.KINDS:
            self.put_aged(old, kind=kind)
            self.put_aged(old, kind=kind, base="http://localhost:9")
            self.put_aged(timedelta(days=30), "TS000002", kind=kind)
        leftover = self.files()[0].parent / "left.tmp"
        leftover.write_text("part")
        self.assertEqual(self.purge(self.make()), "")
        self.assertEqual(len(self.files()), 3)
        for kind in cache.KINDS:
            self.assertIsNotNone(self.make().get(kind, "TS000002"))
        directories = [p for p in self.raw.rglob("*") if p.is_dir()]
        self.assertTrue(all(any(d.iterdir()) for d in directories))

    # REQ-DISQ-049
    def test_purge_age_is_measured_from_the_start_of_the_load(self):
        self.put_aged(timedelta(days=30, hours=1))
        started = (NOW - timedelta(hours=2)).replace(tzinfo=timezone.utc)
        self.purge(self.make(started_at=started))
        self.assertEqual(len(self.files()), 1)

    # REQ-DISQ-049
    def test_purge_with_max_age_zero_keeps_this_runs_entries(self):
        self.put_aged(timedelta(seconds=1), "TS000001")
        self.put_aged(timedelta(0), "TS000002")
        self.purge(self.make(max_age=0))
        self.assertEqual(len(self.files()), 1)

    # REQ-DISQ-049
    def test_purge_leaves_other_raw_files_and_linked_directories(self):
        outside = self.raw.parent / "outside"
        outside.mkdir()
        (outside / "keep.json").write_text("not an entry")
        self.put_aged(timedelta(days=31))
        download = self.raw / "snapshot.json"
        download.write_text("download")
        (self.raw / "companies-house" / "v1" / "link").symlink_to(outside)
        self.assertEqual(self.purge(self.make()), "")
        self.assertTrue(download.exists())
        self.assertTrue((outside / "keep.json").exists())

    # REQ-DISQ-049
    def test_deletion_error_is_one_warning(self):
        self.put_aged(timedelta(days=31), "TS000001")
        self.put_aged(timedelta(days=31), "TS000002")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            warning = self.purge(self.make())
        self.assertEqual(warning,
                         "warning: cannot delete old cache entries\n")

    # REQ-DISQ-049
    def test_purge_without_a_cache_does_nothing(self):
        self.assertEqual(self.purge(self.make()), "")
        self.assertFalse(self.raw.exists())


if __name__ == "__main__":
    unittest.main()
