import json
import socket
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from links.errors import LinksError
from links.loaders.contracts_finder import fetch_releases

SEARCH = "/Published/Notices/OCDS/Search"
SECRET = "INVENTED-SECRET-VALUE"


def _page(*ids, next_url=None) -> bytes:
    page = {"releases": [{"ocid": i} for i in ids]}
    if next_url is not None:
        page["links"] = {"next": next_url}
    return json.dumps(page).encode()


class FetchTest(unittest.TestCase):
    def setUp(self):
        # Served in order: (status, body, extra headers)
        self.replies: list[tuple[int, bytes, dict]] = []
        self.requests: list[str] = []
        self.sleeps: list[float] = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(self.path)
                status, body, headers = (
                    test.replies.pop(0) if test.replies else (404, b"", {})
                )
                self.send_response(status)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def reply(self, body=b"", status=200, **headers):
        self.replies.append(
            (status, body, {k.replace("_", "-"): v for k, v in headers.items()})
        )

    def fetch(self, base=None):
        return list(
            fetch_releases(
                base or self.base,
                date(2026, 1, 1),
                date(2026, 1, 31),
                sleep=self.sleeps.append,
            )
        )

    def fails(self, message, base=None):
        with self.assertRaises(LinksError) as caught:
            self.fetch(base)
        error = caught.exception
        self.assertEqual(str(error), message)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)

    # REQ-CON-002, REQ-CON-003
    def test_requests_the_date_range_under_the_base_url(self):
        self.reply(_page("a"))
        self.assertEqual(self.fetch(self.base + "/"), [{"ocid": "a"}])
        parts = urlsplit(self.requests[0])
        self.assertEqual(parts.path, SEARCH)
        self.assertEqual(
            parse_qs(parts.query),
            {
                "publishedFrom": ["2026-01-01T00:00:00"],
                "publishedTo": ["2026-01-31T23:59:59"],
                "stages": ["award"],
            },
        )
        self.assertIn("T00%3A00%3A00", parts.query)

    # REQ-CON-004
    def test_follows_absolute_and_relative_next_links_to_the_end(self):
        self.reply(_page("a", next_url=f"{self.base}{SEARCH}?cursor=2"))
        self.reply(_page("b", next_url="?cursor=3"))
        self.reply(_page("c", next_url=""))
        self.assertEqual([r["ocid"] for r in self.fetch()], ["a", "b", "c"])
        self.assertEqual(self.requests[1:], [f"{SEARCH}?cursor=2", f"{SEARCH}?cursor=3"])

    # REQ-CON-004
    def test_null_next_ends_the_result(self):
        self.reply(b'{"releases": [], "links": {"next": null}}')
        self.assertEqual(self.fetch(), [])
        self.assertEqual(len(self.requests), 1)

    # REQ-CON-005
    def test_next_page_on_another_server_is_not_requested(self):
        for url in (
            f"http://localhost:{self.port}/x",
            f"https://127.0.0.1:{self.port}/x",
            "http://127.0.0.1:1/x",
            "http://127.0.0.1:bad/x",
            "http://[bad/x",
            "//other.invalid/x",
        ):
            with self.subTest(url=url):
                self.requests.clear()
                self.reply(_page("a", next_url=url))
                self.fails("next page is on another server")
                self.assertEqual(len(self.requests), 1)

    # REQ-CON-004, REQ-CON-008
    def test_repeated_next_page_fails(self):
        self.reply(_page("a", next_url="?cursor=2"))
        self.reply(_page("b", next_url="?cursor=2#again"))
        self.fails("next page repeats an earlier page")
        self.assertEqual(len(self.requests), 2)

    # REQ-CON-007
    def test_retries_429_and_5xx_with_growing_waits(self):
        for status in (429, 500, 503, 599):
            self.reply(status=status)
        self.reply(_page("a"))
        self.assertEqual(self.fetch(), [{"ocid": "a"}])
        self.assertEqual(self.sleeps, [1, 2, 4, 8])
        self.assertEqual(len(set(self.requests)), 1)

    # REQ-CON-007, REQ-CON-008
    def test_gives_up_after_five_attempts(self):
        for _ in range(6):
            self.reply(status=503)
        self.fails("request failed with HTTP 503")
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(self.sleeps, [1, 2, 4, 8])

    # REQ-CON-007
    def test_each_page_has_its_own_attempts(self):
        for body in (_page("a", next_url="?cursor=2"), _page("b")):
            for _ in range(4):
                self.reply(status=500)
            self.reply(body)
        self.assertEqual(len(self.fetch()), 2)
        self.assertEqual(self.sleeps, [1, 2, 4, 8] * 2)

    # REQ-CON-007
    def test_retry_after_seconds_is_used_where_longer(self):
        self.reply(status=429, Retry_After="30")
        self.reply(status=429, Retry_After="1")
        self.reply(status=429, Retry_After="rubbish")
        self.reply(_page())
        self.fetch()
        self.assertEqual(self.sleeps, [30, 2, 4])

    # REQ-CON-007
    def test_retry_after_http_date(self):
        later = datetime.now(timezone.utc) + timedelta(seconds=120)
        self.reply(status=503, Retry_After=format_datetime(later, usegmt=True))
        self.reply(status=503, Retry_After="Thu, 01 Jan 1970 00:00:00 GMT")
        self.reply(_page())
        self.fetch()
        self.assertTrue(110 < self.sleeps[0] <= 120, self.sleeps)
        self.assertEqual(self.sleeps[1], 2)

    # REQ-CON-008, REQ-CON-028
    def test_other_statuses_fail_without_retry(self):
        for status in (201, 204, 400, 403, 404):
            with self.subTest(status=status):
                self.requests.clear()
                self.reply(SECRET.encode() if status != 204 else b"", status)
                self.fails(f"request failed with HTTP {status}")
                self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sleeps, [])

    # REQ-CON-005, REQ-CON-008
    def test_redirects_are_not_followed(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                self.requests.clear()
                self.reply(status=status, Location=f"{self.base}/elsewhere")
                self.fails(f"request failed with HTTP {status}")
                self.assertEqual(len(self.requests), 1)

    # REQ-CON-008
    def test_refused_connection(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.fails("cannot read from the search service", f"http://127.0.0.1:{port}")
        self.assertEqual(self.sleeps, [])

    # REQ-CON-008
    def test_cut_off_body(self):
        body = _page("a")
        self.reply(body[: len(body) // 2], Content_Length=str(len(body)))
        self.fails("cannot read from the search service")

    # REQ-CON-008, REQ-CON-028
    def test_response_that_is_not_a_release_package(self):
        for body in (
            SECRET,
            "",
            "[]",
            "{}",
            '{"releases": {}}',
            f'{{"releases": ["{SECRET}"]}}',
            '{"releases": [], "links": {"next": 2}}',
            "[" * 100000,
        ):
            with self.subTest(body=body[:40]):
                self.reply(body.encode())
                self.fails("response is not a release package")

    # REQ-CON-008
    def test_failure_on_a_later_page(self):
        self.reply(_page("a", next_url="?cursor=2"))
        self.reply(status=404)
        self.fails("request failed with HTTP 404")

    # REQ-CON-006
    def test_next_page_is_requested_only_after_the_previous_one_is_consumed(self):
        self.reply(_page("a", next_url="?cursor=2"))
        self.reply(_page("b"))
        releases = fetch_releases(self.base, date(2026, 1, 1), date(2026, 1, 1))
        next(releases)
        self.assertEqual(len(self.requests), 1)
        next(releases)
        self.assertEqual(len(self.requests), 2)

    # REQ-CON-010: amounts must not pass through float
    def test_fractional_numbers_are_decimals(self):
        self.reply(b'{"releases": [{"amount": 1234567890123456.78}]}')
        self.assertEqual(self.fetch()[0]["amount"], Decimal("1234567890123456.78"))


if __name__ == "__main__":
    unittest.main()
