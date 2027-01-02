"""Shared helpers for the contracts step files (design 4.7): a local fixture
search service, release builders, the fixture awards and the output checks.

All data is invented. The values are distinctive so that they cannot turn up in
counts or messages by chance.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import support

SEARCH_PATH = "/Published/Notices/OCDS/Search"


# Fixture search service

class Reply:
    """One scripted response.

    With status 200 and no body, a release package of `releases` is built. `next`
    overrides links.next. `cut` sends the full Content-Length but half the body.
    """

    def __init__(self, releases=(), *, status=200, body=None, headers=None, delay=0,
                 cut=False, next=None):
        self.releases = list(releases)
        self.status = status
        self.body = body
        self.headers = dict(headers or {})
        self.delay = delay
        self.cut = cut
        self.next = next


class Request:
    """One logged request; times are time.monotonic()."""

    def __init__(self, target):
        parts = urlsplit(target)
        self.path = parts.path
        self.query = {key: values[0] for key, values in
                      parse_qs(parts.query, keep_blank_values=True).items()}
        self.page = int(self.query.get("cursor", 1))
        self.arrived = time.monotonic()
        self.finished = None  # set just before the response is sent


class SearchService:
    """A threaded OCDS search service on 127.0.0.1, on a free port.

    `pages` holds one list of releases or one Reply per page; page n > 1 is
    requested with ?cursor=n and every page but the last links to the next.
    Replies in `script` are used up first, one per request, whatever the page;
    `always`, if set, answers every request after that. `requests` is the log.
    `path` is the one path served (tenders_support.py serves another one).
    """

    def __init__(self, pages=((),), *, script=(), always=None, path=SEARCH_PATH):
        self.path = path
        self.pages = [page if isinstance(page, Reply) else Reply(page) for page in pages]
        self.script = list(script)
        self._scripted = list(script)
        self.always = always
        self.requests = []
        self._lock = threading.Lock()
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                service._answer(self)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def page_url(self, page):
        return f"{self.url}{self.path}?cursor={page}"

    def releases(self):
        """Every release this service holds, served or not."""
        replies = [*self.pages, *self._scripted, *([self.always] if self.always else [])]
        return [release for reply in replies for release in reply.releases]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def _answer(self, handler):
        request = Request(handler.path)
        with self._lock:
            self.requests.append(request)
            reply = self.script.pop(0) if self.script else self.always
        if reply is None:
            if request.path != self.path or not 1 <= request.page <= len(self.pages):
                reply = Reply(status=404, body=b"no such page")
            else:
                reply = self.pages[request.page - 1]
        body = reply.body
        if body is None:
            body = self._package(reply, request.page) if reply.status == 200 else b""
        time.sleep(reply.delay)
        request.finished = time.monotonic()
        handler.send_response(reply.status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        for name, value in reply.headers.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(body[:len(body) // 2] if reply.cut else body)
        handler.close_connection = True

    def _package(self, reply, page):
        package = {"releases": reply.releases}
        following = reply.next or (self.page_url(page + 1) if page < len(self.pages) else None)
        if following:
            package["links"] = {"next": following}
        return json.dumps(package).encode("utf-8")


def start(context, pages=((),), *, current=True, **options):
    """Start a service that stops with the scenario.

    Unless current=False (a second server), it becomes context.service, the one
    "I load contracts" uses. Every service is listed in context.services.
    """
    service = SearchService(pages, **options)
    context.add_cleanup(service.stop)
    if not hasattr(context, "services"):
        context.services = []
    context.services.append(service)
    if current:
        context.service = service
    return service


def load_contracts(context, date_from, date_to):
    """`links load contracts` against context.service; remembers the range."""
    context.loaded_range = (date_from, date_to)
    return support.run(context, "load", "contracts", "--from", date_from, "--to", date_to,
                       "--base-url", context.service.url)


# Failures, shared by both services' request scenarios

FAILURES = {
    "HTTP 429 twice": (2, 429, {}),
    "HTTP 503 once": (1, 503, {}),
    'HTTP 429 with "Retry-After: 3" once': (1, 429, {"Retry-After": "3"}),
}


def failure_script(failures):
    """The scripted replies of one of FAILURES."""
    times, status, headers = FAILURES[failures]
    return [Reply(status=status, headers=headers) for _ in range(times)]


def bad_page(bad, problem):
    """A page holding `bad` with this problem; its content must not reach the output."""
    replies = {
        "returns HTTP 404": dict(status=404, body=json.dumps(bad).encode("utf-8")),
        "is not JSON": dict(body=f"<html>{json.dumps(bad)}</html>".encode("utf-8")),
        "has no releases array": dict(body=json.dumps({"notices": [bad]}).encode("utf-8")),
        "closes the connection halfway": dict(cut=True),
    }
    return Reply([bad], **replies[problem])


LOADED_TABLES = ("contracts", "contract_suppliers", "supplier_company_links", "load_runs")


def loaded_tables(context):
    """Every row of the tables a contracts or tenders load writes."""
    return {table: support.query(context, f'SELECT * FROM "{table}" ORDER BY ALL')
            for table in LOADED_TABLES}


# Release builders (design 4.7, "Body shape"); a None argument leaves the key out

def _without_none(**fields):
    return {key: value for key, value in fields.items() if value is not None}


def release(ocid, release_id, date=None, *, awards=(), parties=(), title=None, buyer=None):
    return _without_none(
        ocid=ocid, id=release_id, date=date, tag=["award"],
        tender=None if title is None else {"title": title},
        buyer=None if buyer is None else {"name": buyer},
        parties=list(parties), awards=list(awards))


def award(award_id, *, suppliers=(), status="active", date=None, amount=None,
          currency="GBP", title=None):
    return _without_none(
        id=award_id, status=status, date=date, title=title,
        value=None if amount is None else {"amount": amount, "currency": currency},
        suppliers=list(suppliers))


def supplier(supplier_id=None, name=None):
    """An entry of awards[].suppliers[]."""
    return _without_none(id=supplier_id, name=name)


def party(party_id=None, name=None, *, roles=("supplier",), postcode=None, street=None,
          coh=None, identifier=None, additional=None):
    """An entry of parties[]. `coh` is short for a GB-COH identifier."""
    if coh is not None:
        identifier = {"scheme": "GB-COH", "id": coh}
    address = _without_none(streetAddress=street, postalCode=postcode)
    return _without_none(
        id=party_id, name=name, roles=list(roles), address=address or None,
        identifier=identifier, additionalIdentifiers=additional)


# The fixture awards: 2 pages, 3 awards, 4 awarded suppliers. Against
# fixture_companies() each link method occurs once and one supplier is unmatched.

FIXTURE_FROM = "2026-12-01"
FIXTURE_TO = "2026-12-02"
FIXTURE_BUYER = "Kestrelmoor Invented Borough Council"
# By company_number: GB-COH, with a name and postcode no company has.
BY_NUMBER = {"id": "party-fx-otter", "name": "Otterquill Invented Ltd",
             "postcode": "ZZ3 1QX", "coh": "TS000101"}
# By name_postcode: no GB-COH.
BY_NAME_POSTCODE = {"id": "party-fx-badger", "name": "Badgerquill Invented Ltd",
                    "postcode": "ZZ4 2QX"}
# By name: no GB-COH and no postcode.
BY_NAME = {"id": "party-fx-heron", "name": "Heronquill Invented Ltd"}
# Matches nothing.
UNMATCHED = {"id": "party-fx-lynx", "name": "Lynxquill Invented Ltd", "postcode": "ZZ5 3QX"}


def fixture_companies():
    """Snapshot rows that link three of the four fixture suppliers, one by each method."""
    return [
        support.company("TS000101", CompanyName="WALRUSQUILL INVENTED LTD",
                        **{"RegAddress.PostCode": "ZZ6 4QX"}),
        support.company("TS000102", CompanyName=BY_NAME_POSTCODE["name"].upper(),
                        **{"RegAddress.PostCode": BY_NAME_POSTCODE["postcode"]}),
        support.company("TS000103", CompanyName=BY_NAME["name"].upper(),
                        **{"RegAddress.PostCode": "ZZ7 5QX"}),
    ]


def _fixture_release(number, title, amount, *suppliers):
    buyer = party("party-fx-buyer", FIXTURE_BUYER, roles=("buyer",))
    parties = [party(s["id"], s["name"], postcode=s.get("postcode"), coh=s.get("coh"))
               for s in suppliers]
    return release(
        f"ocds-fx-{number}", f"release-fx-{number}", "2026-12-01T09:00:00Z",
        title=title, buyer=FIXTURE_BUYER, parties=[buyer, *parties],
        awards=[award(f"award-fx-{number}", date="2026-11-20T00:00:00Z", amount=amount,
                      suppliers=[supplier(s["id"], s["name"]) for s in suppliers])])


def fixture_pages():
    return [
        [_fixture_release("ibis", "Invented ibisquill cleaning", 48123.45,
                          BY_NUMBER, BY_NAME_POSTCODE),
         _fixture_release("newt", "Invented newtquill catering", 59234.56, BY_NAME)],
        [_fixture_release("vole", "Invented volequill repairs", 61345.67, UNMATCHED)],
    ]


def load_fixture_awards(context):
    """Given-state: the fixture awards loaded from a new service (context.service)."""
    start(context, fixture_pages())
    result = load_contracts(context, FIXTURE_FROM, FIXTURE_TO)
    assert result.returncode == 0, (
        f"setup contracts load exited {result.returncode}: {result.stderr}{result.stdout}")


# Output checks

IDENTIFYING_KEYS = {"ocid", "id", "title", "name", "postalCode", "streetAddress",
                    "email", "telephone"}
ALL_VALUE_KEYS = IDENTIFYING_KEYS | {"date", "dateSigned", "amount"}


def release_values(context, keys=IDENTIFYING_KEYS):
    """The values under `keys`, at any depth, of every release of every service."""
    found = set()

    def walk(node, key=None):
        if isinstance(node, dict):
            for child_key, child in node.items():
                walk(child, child_key)
        elif isinstance(node, list):
            for child in node:
                walk(child, key)
        elif key in keys and node not in (None, ""):
            found.add(str(node))

    for service in getattr(context, "services", []):
        walk(service.releases())
    return found


def assert_not_in_output(context, values):
    """Neither stdout nor stderr holds any value, ignoring case."""
    assert values, "no values to look for"
    output = context.result.stdout + context.result.stderr
    assert output.strip(), "the command printed nothing"
    leaked = sorted(value for value in values if value.casefold() in output.casefold())
    assert not leaked, f"values {leaked} in output: {output!r}"
