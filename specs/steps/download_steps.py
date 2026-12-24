"""Download steps (REQ-CH-004 to 008): a fixture download site on 127.0.0.1.

The site serves a download page with relative links and valid synthetic zips, and
records every request, as described in design 4.2 and 4.5.
"""
import io
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from behave import given, then, when

import support

PAGE = "/en_output.html"
RAW_DIR = "data/raw"
ZIP_NAME = "BasicCompanyDataAsOneFile-2026-12-01.zip"
PART_NAMES = [f"BasicCompanyData-2026-12-01-part{n}_7.zip" for n in range(1, 8)]


def zip_bytes(name):
    """A valid snapshot zip whose content differs for every file name."""
    member = name.removesuffix(".zip") + ".csv"
    rows = [support.company(f"TS{n:06d}", CompanyName=f"INVENTED {member} {n} LTD")
            for n in range(1, 201)]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(member, support.csv_text(rows))
    return out.getvalue()


class FixtureSite:
    def __init__(self, names, page_status=200, truncate=False):
        self.files = {name: zip_bytes(name) for name in names}
        self.page_status = page_status
        self.truncate = truncate
        self.requests = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                site.requests.append(self.path)
                site.respond(self)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def respond(self, handler):
        name = handler.path.lstrip("/")
        if handler.path == PAGE:
            links = "".join(f'<li><a href="{n}">{n}</a></li>' for n in self.files)
            status, kind = self.page_status, "text/html"
            body = f"<html><body><ul>{links}</ul></body></html>".encode()
        elif name in self.files:
            status, kind, body = 200, "application/zip", self.files[name]
        else:
            status, kind, body = 404, "text/plain", b"not found"
        handler.send_response(status)
        handler.send_header("Content-Type", kind)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        if self.truncate and name in self.files:
            body = body[:len(body) // 2]  # HTTP/1.0: the connection closes after this
        handler.wfile.write(body)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def start_site(context, names, **options):
    context.site = FixtureSite(names, **options)
    context.add_cleanup(context.site.close)


def raw_files(context):
    raw = context.workdir / RAW_DIR
    return sorted(path.name for path in raw.iterdir()) if raw.is_dir() else []


def assert_requested(context, path):
    assert path in context.site.requests, (
        f"the fixture site was not asked for {path}: {context.site.requests}")


@given("a fixture download site whose page links:")
def site_with_links(context):
    start_site(context, [row["file"] for row in context.table])


@given('a fixture download site offering "{name:Quoted}"')
def site_offering(context, name):
    start_site(context, [name])
    context.zip_name = name


@given("a fixture download site where the page returns HTTP {status:d}")
def site_with_failing_page(context, status):
    start_site(context, [ZIP_NAME], page_status=status)


@given("a fixture download site where the page links only the part zips")
def site_with_part_zips(context):
    start_site(context, PART_NAMES)


@given("a fixture download site that closes the connection halfway through the zip")
def site_truncating(context):
    start_site(context, [ZIP_NAME], truncate=True)


@given("that zip is already in the raw directory")
def zip_already_downloaded(context):
    path = context.workdir / RAW_DIR / context.zip_name
    path.parent.mkdir(parents=True, exist_ok=True)
    # Not the served bytes, so a second download would show.
    context.existing_bytes = zip_bytes("earlier-" + context.zip_name)
    path.write_bytes(context.existing_bytes)
    context.existing_mtime = path.stat().st_mtime_ns


@when('I run "links download companies" with --base-url set to the fixture site')
def download_from_site(context):
    support.run(context, "download", "companies", "--base-url", context.site.url,
                env={"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})


@then('the raw directory contains only "{name:Quoted}"')
def raw_contains_only(context, name):
    assert raw_files(context) == [name], f"raw directory holds {raw_files(context)}"


@then("the downloaded file is identical to the one served")
def download_is_identical(context):
    names = raw_files(context)
    assert len(names) == 1 and names[0] in context.site.files, f"raw directory holds {names}"
    assert_requested(context, "/" + names[0])
    data = (context.workdir / RAW_DIR / names[0]).read_bytes()
    assert data == context.site.files[names[0]], f"{names[0]} differs from the served file"


@then("the fixture site received no request for the zip")
def zip_not_requested(context):
    assert_requested(context, PAGE)
    zips = [path for path in context.site.requests if path.endswith(".zip")]
    assert not zips, f"the zip was requested: {zips}"


@then("the file in the raw directory is unchanged")
def raw_file_unchanged(context):
    assert raw_files(context) == [context.zip_name], f"raw directory holds {raw_files(context)}"
    path = context.workdir / RAW_DIR / context.zip_name
    assert path.read_bytes() == context.existing_bytes, "the existing file was overwritten"
    assert path.stat().st_mtime_ns == context.existing_mtime, "the existing file was rewritten"


@then("the raw directory contains no zip")
def raw_has_no_zip(context):
    assert_requested(context, PAGE)
    zips = [name for name in raw_files(context) if ".zip" in name]
    assert not zips, f"raw directory holds {zips}"


@then('the raw directory has no file named "{name:Quoted}"')
def raw_has_no_file(context, name):
    assert_requested(context, "/" + name)
    left = [f for f in raw_files(context) if f in (name, name + ".part")]
    assert not left, f"raw directory holds {left}"
