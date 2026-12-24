import io
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from links.errors import LinksError
from links.loaders.companies_house import download_latest


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("snapshot.csv", "CompanyName\nINVENTED LTD\n" * 100)
    return buf.getvalue()


ZIP = _zip()
PREFIX = "BasicCompanyDataAsOneFile-"
NEWEST = PREFIX + "2026-12-01.zip"


def _page(*hrefs: str) -> bytes:
    return "".join(f'<a href="{h}">file</a>' for h in hrefs).encode()


class DownloadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name) / "data" / "raw"
        # path -> (status, body, Content-Length or None to omit)
        self.routes: dict[str, tuple[int, bytes, int | None]] = {}
        self.requests: list[str] = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(self.path)
                status, body, length = test.routes.get(self.path, (404, b"", 0))
                self.send_response(status)
                if length is not None:
                    self.send_header("Content-Length", str(length))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"

    def serve(self, path, body, status=200, length=-1):
        self.routes[path] = (status, body, len(body) if length == -1 else length)

    def assert_fails(self):
        with self.assertRaises(LinksError):
            download_latest(self.base, self.raw)
        self.assertEqual(list(self.raw.glob("*")), [])

    # REQ-CH-004, REQ-CH-005
    def test_newest_link_in_middle_of_page(self):
        self.serve("/en_output.html", _page(
            PREFIX + "2026-11-01.zip",
            NEWEST,
            PREFIX + "2026-10-01.zip",
            PREFIX + "2026-13-01.zip",
            "BasicCompanyData-2027-01-01-part1_7.zip",
            "ftp://127.0.0.1/" + PREFIX + "2027-01-01.zip",
            "http://[bad",
        ))
        self.serve("/" + NEWEST, ZIP)
        path, fetched = download_latest(self.base + "/", self.raw)
        self.assertEqual((path, fetched), (self.raw / NEWEST, True))
        self.assertEqual(path.read_bytes(), ZIP)
        self.assertEqual(list(self.raw.iterdir()), [path])
        self.assertEqual(self.requests, ["/en_output.html", "/" + NEWEST])

    # REQ-CH-004
    def test_download_without_content_length(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.serve("/" + NEWEST, ZIP, length=None)
        path, _ = download_latest(self.base, self.raw)
        self.assertEqual(path.read_bytes(), ZIP)

    # REQ-CH-006
    def test_existing_zip_is_not_requested(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.raw.mkdir(parents=True)
        (self.raw / NEWEST).write_bytes(b"kept")
        self.assertEqual(download_latest(self.base, self.raw), (self.raw / NEWEST, False))
        self.assertEqual((self.raw / NEWEST).read_bytes(), b"kept")
        self.assertEqual(self.requests, ["/en_output.html"])

    # REQ-CH-007
    def test_page_error(self):
        self.serve("/en_output.html", _page(NEWEST), status=500)
        self.assert_fails()

    # REQ-CH-007
    def test_truncated_page(self):
        self.serve("/en_output.html", _page(NEWEST), length=1000)
        self.assert_fails()

    # REQ-CH-007
    def test_page_without_one_file_zip(self):
        self.serve("/en_output.html", _page("BasicCompanyData-2026-12-01-part1_7.zip"))
        self.assert_fails()

    # REQ-CH-007
    def test_invalid_base_url(self):
        with self.assertRaises(LinksError):
            download_latest("not a url", self.raw)

    # REQ-CH-008
    def test_truncated_transfer(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.serve("/" + NEWEST, ZIP[: len(ZIP) // 2], length=len(ZIP))
        self.assert_fails()

    # REQ-CH-008: a whole zip that is still shorter than announced
    def test_short_of_content_length(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.serve("/" + NEWEST, ZIP, length=len(ZIP) + 10)
        self.assert_fails()

    # REQ-CH-008
    def test_not_a_zip_without_content_length(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.serve("/" + NEWEST, ZIP[: len(ZIP) // 2], length=None)
        self.assert_fails()

    # REQ-CH-008
    def test_zip_request_fails(self):
        self.serve("/en_output.html", _page(NEWEST))
        self.assert_fails()


if __name__ == "__main__":
    unittest.main()
