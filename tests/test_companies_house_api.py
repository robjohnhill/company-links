import json
import os
import socket
import threading
import time
import unittest
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from links.errors import LinksError
from links.loaders import companies_house_api
from links.loaders.companies_house_api import Client, check_base_url

KEY = "test-key-0000"
ENCODED = b64encode(f"{KEY}:".encode()).decode()
SECRET = "INVENTED-SECRET-VALUE"
REFUSED = "--base-url must be https, or http to localhost or 127.0.0.1"
UNREADABLE = "cannot read from the Companies House API"


class CheckBaseUrlTest(unittest.TestCase):
    # REQ-DISQ-006, REQ-DISQ-048
    def test_accepted(self):
        for value, expected in (
            ("https://api.example.invalid", "https://api.example.invalid"),
            ("https://api.example.invalid/", "https://api.example.invalid"),
            ("https://api.example.invalid:8443/v1/", "https://api.example.invalid:8443/v1"),
            ("http://localhost:8000", "http://localhost:8000"),
            ("http://127.0.0.1/", "http://127.0.0.1"),
        ):
            with self.subTest(value=value):
                self.assertEqual(check_base_url(value), expected)

    # REQ-DISQ-048, REQ-DISQ-004
    def test_refused_without_opening_a_connection(self):
        values = (
            "",
            "localhost",
            "https://",
            "https:///path",
            "http://api.example.invalid",
            "http://127.0.0.1.example.invalid",
            "http://localhost.example.invalid",
            "http://localhost@other.host",
            "http://localhost:80@other.host",
            "http://localhost\\@other.host",
            "https://user:pass@api.example.invalid",
            "http://127.0.0.2",
            "http://127.1",
            "http://[::1]",
            "http://[bad",
            "ftp://127.0.0.1",
            "file:///etc/hosts",
            "http://localhost:bad",
            "http://localhost:99999",
            "https://api.example.invalid?x=1",
            "https://api.example.invalid#x",
        )
        with (
            mock.patch("socket.socket.connect") as connect,
            mock.patch("socket.getaddrinfo") as lookup,
        ):
            for value in values:
                for check in (check_base_url, lambda v: Client(v, KEY)):
                    with self.subTest(value=value):
                        with self.assertRaises(LinksError) as caught:
                            check(value)
                        self.assertEqual(str(caught.exception), REFUSED)
                        self.assertIsNone(caught.exception.__context__)
            connect.assert_not_called()
            lookup.assert_not_called()


class ClientTest(unittest.TestCase):
    def setUp(self):
        # Served in order: (status, body, extra headers); status None closes the
        # connection without a response. With none left, `default` is served.
        self.replies: list[tuple[int | None, bytes, dict]] = []
        self.default = (200, b"{}", {})
        self.requests: list[tuple[str, str | None, float]] = []
        self.sleeps: list[float] = []
        self.now = 1000.0
        self.duration = 0.0  # fake seconds each request takes
        self.delay = 0.0  # real seconds before each answer
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(
                    (self.path, self.headers.get("Authorization"), test.now)
                )
                test.now += test.duration
                time.sleep(test.delay)
                status, body, headers = (
                    test.replies.pop(0) if test.replies else test.default
                )
                if status is None:
                    return
                try:
                    self.send_response(status)
                    for name, value in {
                        "Content-Length": str(len(body)),
                        **headers,
                    }.items():
                        self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # the client gave up waiting

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(
            target=server.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def client(self, base=None):
        return Client(
            base or self.base, KEY, sleep=self.sleep, clock=lambda: self.now
        )

    def reply(self, status=200, body=b"", **headers):
        self.replies.append(
            (status, body, {k.replace("_", "-"): v for k, v in headers.items()})
        )

    def fails(self, message, base=None):
        with self.assertRaises(LinksError) as caught:
            self.client(base).get("/company/TS000001/officers", {"q": SECRET})
        error = caught.exception
        self.assertEqual(str(error), message)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)

    # REQ-DISQ-002, REQ-DISQ-006
    def test_request_and_object(self):
        self.reply(body=json.dumps({"total_results": 0, "items": []}).encode())
        answer = self.client(self.base + "/v1/").get(
            "/search/disqualified-officers", {"q": "ALEX SAMPLE", "start_index": 0}
        )
        self.assertEqual(answer, (200, {"total_results": 0, "items": []}))
        path, authorization, _ = self.requests[0]
        self.assertEqual(urlsplit(path).path, "/v1/search/disqualified-officers")
        self.assertEqual(
            parse_qs(urlsplit(path).query), {"q": ["ALEX SAMPLE"], "start_index": ["0"]}
        )
        self.assertEqual(authorization, f"Basic {ENCODED}")

    # REQ-DISQ-006
    def test_no_params_sends_no_query(self):
        self.client().get("/disqualified-officers/natural/DQ1")
        self.assertEqual(self.requests[0][0], "/disqualified-officers/natural/DQ1")

    # REQ-DISQ-009
    def test_404_is_returned_without_retry(self):
        self.reply(404, SECRET.encode())
        self.assertEqual(self.client().get("/x"), (404, None))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sleeps, [])

    # REQ-DISQ-007
    def test_no_more_than_600_attempts_in_300_seconds(self):
        self.duration = 0.125
        self.reply(503)  # a retry counts too
        client = self.client()
        for _ in range(1210):
            client.get("/x")
        times = [when for _, _, when in self.requests]
        self.assertEqual(len(times), 1211)
        for first, later in zip(times, times[600:]):
            # The first of 601 attempts ended at least 300 s before the last began.
            self.assertGreaterEqual(later - (first + self.duration), 300)
        # The 1 s retry wait, then the rest of the period.
        self.assertEqual(self.sleeps[:2], [1, 300 - (599 * 0.125 + 1)])

    # REQ-DISQ-007
    def test_waits_only_for_the_rest_of_the_period(self):
        self.duration = 0.5
        client = self.client()
        for _ in range(605):
            client.get("/x")
        self.assertEqual(self.sleeps, [0.5])

    # REQ-DISQ-008
    def test_429_waits_and_gives_up_after_six_attempts(self):
        self.default = (429, b"", {})
        self.fails("request failed with HTTP 429")
        self.assertEqual(len(self.requests), 6)
        self.assertEqual(self.sleeps, [10, 20, 40, 80, 160])

    # REQ-DISQ-008
    def test_retry_after_seconds(self):
        for value in ("2", "0", "-5", "rubbish", "1.5"):
            self.reply(429, Retry_After=value)
        self.assertEqual(self.client().get("/x"), (200, {}))
        self.assertEqual(self.sleeps, [2, 0, 0, 80, 160])

    # REQ-DISQ-008
    def test_retry_after_http_date(self):
        later = datetime.now(timezone.utc) + timedelta(seconds=120)
        self.reply(429, Retry_After=format_datetime(later, usegmt=True))
        self.reply(429, Retry_After="Thu, 01 Jan 1970 00:00:00 GMT")
        self.client().get("/x")
        self.assertTrue(110 < self.sleeps[0] <= 120, self.sleeps)
        self.assertEqual(self.sleeps[1], 0)

    # REQ-DISQ-009
    def test_5xx_waits_and_gives_up_after_five_attempts(self):
        self.default = (503, SECRET.encode(), {"Retry-After": "99"})
        self.fails("request failed with HTTP 503")
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(self.sleeps, [1, 2, 4, 8])

    # REQ-DISQ-008, REQ-DISQ-009
    def test_wait_and_limit_follow_the_attempt_number(self):
        for status in (500, 429, 599, 429, 429):
            self.reply(status)
        self.assertEqual(self.client().get("/x"), (200, {}))
        self.assertEqual(self.sleeps, [1, 20, 4, 80, 160])

    # REQ-DISQ-009
    def test_closed_connection_is_retried(self):
        self.reply(None)
        self.assertEqual(self.client().get("/x"), (200, {}))
        self.assertEqual(self.sleeps, [1])
        self.default = (None, b"", {})
        self.fails(UNREADABLE)
        self.assertEqual(len(self.requests), 2 + 5)

    # REQ-DISQ-009
    def test_refused_connection(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.fails(UNREADABLE, f"http://127.0.0.1:{port}")
        self.assertEqual(self.sleeps, [1, 2, 4, 8])

    # REQ-DISQ-009
    def test_timeout(self):
        self.delay = 0.5
        with mock.patch.object(companies_house_api, "_TIMEOUT", 0.05):
            self.fails(UNREADABLE)
        self.assertEqual(self.sleeps, [1, 2, 4, 8])

    # REQ-DISQ-009
    def test_cut_off_body(self):
        for status in (200, 404):
            with self.subTest(status=status):
                self.sleeps.clear()
                self.reply(status, b"{}", Content_Length="50")
                self.assertEqual(self.client().get("/x"), (200, {}))
                self.assertEqual(self.sleeps, [1])
        self.default = (200, b"{}", {"Content-Length": "50"})
        self.fails(UNREADABLE)

    # REQ-DISQ-005
    def test_redirects_are_not_followed(self):
        for status in (301, 302, 303, 307, 308):
            for location in (f"{self.base}/elsewhere", "http://[bad", "ftp://x/"):
                with self.subTest(status=status, location=location):
                    self.requests.clear()
                    self.reply(status, Location=location)
                    self.fails(f"request failed with HTTP {status}")
                    self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sleeps, [])

    # REQ-DISQ-004, REQ-DISQ-014
    def test_other_statuses_fail_without_retry_or_response_text(self):
        for status in (201, 204, 400, 401, 403):
            with self.subTest(status=status):
                self.requests.clear()
                body = b"" if status == 204 else f"{SECRET} {KEY} {ENCODED}".encode()
                self.reply(status, body)
                self.fails(f"request failed with HTTP {status}")
                self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sleeps, [])

    # REQ-DISQ-014
    def test_200_that_is_not_a_json_object(self):
        for body in (SECRET, "", "[]", "null", f'"{SECRET}"', "\xff", "[" * 200000):
            with self.subTest(body=body[:40]):
                self.requests.clear()
                self.reply(body=body.encode("latin-1"))
                self.fails("response is not a JSON object")
                self.assertEqual(len(self.requests), 1)

    # REQ-DISQ-004
    def test_proxy_variables_are_ignored_for_plain_http(self):
        proxy = "http://127.0.0.1:1"
        names = ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY")
        with mock.patch.dict(os.environ, {name: proxy for name in names}):
            for name in ("no_proxy", "NO_PROXY"):
                os.environ.pop(name, None)
            self.assertEqual(self.client().get("/x"), (200, {}))
        self.assertEqual(self.sleeps, [])


if __name__ == "__main__":
    unittest.main()
