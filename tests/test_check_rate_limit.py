import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_rate_limit  # noqa: E402

# A stand-in for `python -m links load officers`, using the real API client.
# MODE: "good", "paused" (a gap after every third), "concurrent", "short" or "fail".
_FAKE = """
import os, sys, threading, time
import duckdb
from links.loaders.companies_house_api import Client

mode = sys.argv[1]
args = sys.argv[2:]
assert args[:2] == ["load", "officers"]
url = args[args.index("--base-url") + 1]
con = duckdb.connect(args[args.index("--db") + 1], read_only=True)
numbers = [r[0] for r in con.execute(
    "SELECT DISTINCT company_number FROM supplier_company_links ORDER BY 1").fetchall()]
con.close()
assert os.environ["COMPANIES_HOUSE_API_KEY"] == "test-key-0000"
assert not os.path.exists(os.environ["LINKS_DATA"])
print("SECRET-LOAD-OUTPUT")
client = Client(url, "test-key-0000")
get = lambda n: client.get("/company/" + n + "/officers")
if mode == "concurrent":
    threads = [threading.Thread(target=get, args=(n,)) for n in numbers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
else:
    for i, n in enumerate(numbers[1:] if mode == "short" else numbers):
        if mode == "paused" and i and i % 3 == 0:
            time.sleep(0.6)
        assert get(n)[0] == 200
sys.exit(1 if mode == "fail" else 0)
"""


class CheckRateLimitTest(unittest.TestCase):
    def run_script(self, mode, companies=5, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"COMPANIES_HOUSE_API_KEY": "real-key"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_rate_limit.main(
                ["--companies", str(companies)],
                command=[sys.executable, "-c", _FAKE, mode], **kwargs)
        self.assertNotIn("SECRET", out.getvalue() + err.getvalue())
        return code, out.getvalue().splitlines(), err.getvalue()

    # REQ-DISQ-007
    def test_passes_and_prints_counts(self):
        code, out, err = self.run_script("good")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, [
            "companies: 5", "requests: 5", "most requests in any 300 s: 5",
            "overlapping requests: 0"])

    # REQ-DISQ-007
    def test_more_than_the_limit_in_a_window_fails(self):
        code, _, err = self.run_script("good", limit=3)
        self.assertEqual(code, 1)
        self.assertIn("error: more than 3 requests in 300 s", err)

    # REQ-DISQ-007
    def test_requests_spread_over_windows_pass(self):
        code, out, err = self.run_script("paused", companies=7, limit=3, window=0.5)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("most requests in any 0.5 s: 3", out)

    # REQ-DISQ-007
    def test_overlapping_requests_fail(self):
        code, out, err = self.run_script("concurrent", delay=0.5)
        self.assertEqual(code, 1)
        self.assertNotIn("overlapping requests: 0", out)
        self.assertIn("error: requests overlapped", err)

    # REQ-DISQ-007
    def test_failed_or_incomplete_load_fails(self):
        code, _, err = self.run_script("fail")
        self.assertEqual(code, 1)
        self.assertIn("error: load failed with exit code 1", err)
        code, _, err = self.run_script("short")
        self.assertEqual(code, 1)
        self.assertIn("error: fewer requests than companies", err)

    # REQ-DISQ-007: the period is half open, so exactly 300 s apart is allowed.
    def test_most_in_window(self):
        most = check_rate_limit.most_in_window
        self.assertEqual(most([], 300), 0)
        self.assertEqual(most([0, 300], 300), 1)
        self.assertEqual(most([299, 0, 300, 1], 300), 3)

    def test_companies_must_be_positive(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            check_rate_limit.main(["--companies", "0"])


if __name__ == "__main__":
    unittest.main()
