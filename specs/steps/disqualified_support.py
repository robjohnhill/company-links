"""Shared helpers for the disqualification step files (design 4.9): the fixture
API, the response body builders, the linked companies, the fixture case and the
load commands.

All data is invented. The other disqualified_*_steps files build on these:

- `start(context)` gives an empty fixture API; `fixture_case(context, ...)` gives
  one holding the fixture case, with its linked companies loaded. Either becomes
  context.api and context.service.
- Change `api.officers`, `api.searches` and `api.details` to change what is
  served; `api.on(...)`, `api.script`, `api.always` and `api.delay` script other
  answers; `api.clear_rules()` removes them ("the problem is fixed").
- `load_officers`, `load_disqualifications`, `load_both` and `write_report` run
  the CLI; `remember_rows` / `all_rows` compare the database.
"""
import base64
import copy
import csv
import json
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import contracts_support as contracts
import support

KEY = "test-key-0000"
KEY_VARIABLE = "COMPANIES_HOUSE_API_KEY"
BASIC = "Basic " + base64.b64encode(f"{KEY}:".encode("ascii")).decode("ascii")

NUMBER_1 = "TS000001"
NUMBER_2 = "TS000002"
NUMBER_3 = "TS000003"
DIRECTOR_ID = "OFF1"
DIRECTOR_NAME = "SAMPLE, Alex Quinn"
DIRECTOR_KEY = "ALEX QUINN SAMPLE"
DISQUALIFIED_ID = "DQ1"
SNAPSHOT_DATE = "2026-12-01"
REPORT_DIR = "reports"


# Response bodies (design 4.9); a None argument leaves the key out

def _without_none(**fields):
    return {key: value for key, value in fields.items() if value is not None}


def birth(text):
    """"1970-03-15" or "1970-03" as the officer list's date_of_birth object."""
    year, month = text.split("-")[:2]
    return {"month": int(month), "year": int(year)}


def officer_item(officer_id=DIRECTOR_ID, name=DIRECTOR_NAME, *, role="director",
                 appointed_on="2020-01-01", born="1970-03", resigned_on=None):
    links = None
    if officer_id is not None:
        links = {"officer": {"appointments": f"/officers/{officer_id}/appointments"}}
    return _without_none(
        name=name, officer_role=role, appointed_on=appointed_on, resigned_on=resigned_on,
        date_of_birth=None if born is None else birth(born), links=links)


def search_item(officer_id=DISQUALIFIED_ID, *, title="Alex Quinn SAMPLE", born="1970-03-15",
                kind="natural"):
    """`kind` is "natural" or "corporate"."""
    return _without_none(
        title=title, kind="searchresults#disqualified-officer", date_of_birth=born,
        links={"self": f"/disqualified-officers/{kind}/{officer_id}"})


def disqualification(disqualified_from="2025-01-01", disqualified_until="2030-01-01", *,
                     case_identifier="CASE1", company_names=("INVENTED PRIOR VENTURE LTD",)):
    return _without_none(
        case_identifier=case_identifier, disqualified_from=disqualified_from,
        disqualified_until=disqualified_until, company_names=list(company_names))


def permission(company_name, granted_on="2025-01-01", expires_on="2030-01-01",
               court_name="Invented Court"):
    return _without_none(company_names=[company_name], granted_on=granted_on,
                         expires_on=expires_on, court_name=court_name)


def details(*, forename="Alex", other_forenames="Quinn", surname="SAMPLE", born="1970-03-15",
            disqualifications=None, permissions=()):
    return _without_none(
        forename=forename, other_forenames=other_forenames, surname=surname,
        date_of_birth=born,
        disqualifications=[disqualification()] if disqualifications is None
        else list(disqualifications),
        permissions_to_act=list(permissions) or None)


# Fixture API

class Reply:
    """One scripted answer.

    With status 200 and no body, the data the API holds is served. A dict or
    list body is sent as JSON, bytes as they are. `cut` sends the full
    Content-Length but half the body; `close` closes the connection unanswered.
    """

    def __init__(self, *, status=200, body=None, headers=None, delay=0, cut=False,
                 close=False):
        self.status = status
        self.body = body
        self.headers = dict(headers or {})
        self.delay = delay
        self.cut = cut
        self.close = close


class Request:
    """One logged request; times are time.monotonic().

    `kind` is "officers", "search", "details" or None (any other path); `ident`
    is the company number, the search's q or the officer ID.
    """

    def __init__(self, target, authorization):
        self.arrived = time.monotonic()
        self.finished = None  # set just before the response is sent
        self.target = target
        self.authorization = authorization
        parts = urlsplit(target)
        self.path = parts.path
        self.query = {key: values[0] for key, values in
                      parse_qs(parts.query, keep_blank_values=True).items()}
        self.items_per_page = self.query.get("items_per_page")
        self.start = int(self.query.get("start_index", 0))
        self.kind = self.ident = None
        segments = [unquote(segment) for segment in parts.path.split("/")[1:]]
        if len(segments) == 3 and segments[0] == "company" and segments[2] == "officers":
            self.kind, self.ident = "officers", segments[1]
        elif segments == ["search", "disqualified-officers"]:
            self.kind, self.ident = "search", self.query.get("q")
        elif len(segments) == 3 and segments[:2] == ["disqualified-officers", "natural"]:
            self.kind, self.ident = "details", segments[2]


class FixtureAPI:
    """A threaded Companies House API on 127.0.0.1, on a free port.

    officers: company number -> officer items (else an empty list is served)
    searches: q -> search items (else an empty list is served)
    details:  officer ID -> details body (else 404)

    Each request is answered by the first of: the next reply in `script`, the
    first matching rule of `on()`, `always`, the data. `delay` delays every
    answer. `requests` is the log.
    """

    def __init__(self):
        self.officers = {}
        self.searches = {}
        self.details = {}
        self.script = []
        self.always = None
        self.delay = 0
        self.requests = []
        self._rules = []
        self._lock = threading.Lock()
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                api._answer(self)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}"
        self.localhost_url = f"http://localhost:{port}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def on(self, kind, reply, *, ident=None, start=None, times=None):
        """Answer matching requests with `reply`; None matches anything."""
        self._rules.append({"kind": kind, "ident": ident, "start": start,
                            "reply": reply, "times": times})

    def clear_rules(self):
        self._rules.clear()
        self.script.clear()
        self.always = None

    def of_kind(self, kind):
        return [request for request in self.requests if request.kind == kind]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def _scripted(self, request):
        if self.script:
            return self.script.pop(0)
        for rule in self._rules:
            if (rule["times"] != 0
                    and all(rule[key] in (None, getattr(request, key))
                            for key in ("kind", "ident", "start"))):
                if rule["times"] is not None:
                    rule["times"] -= 1
                return rule["reply"]
        return self.always

    def _data(self, request):
        """(status, body) served from the data."""
        if request.kind in ("officers", "search"):
            source = self.officers if request.kind == "officers" else self.searches
            items = source.get(request.ident, [])
            return 200, {"total_results": len(items),
                         "items": items[request.start:request.start + 100]}
        if request.kind == "details" and request.ident in self.details:
            return 200, self.details[request.ident]
        return 404, None

    def _answer(self, handler):
        request = Request(handler.path, handler.headers.get("Authorization"))
        with self._lock:
            self.requests.append(request)
            reply = self._scripted(request) or Reply()
        status, body = reply.status, reply.body
        if status == 200 and body is None and not reply.close:
            status, body = self._data(request)
        if body is None:
            body = b""
        elif not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        time.sleep(self.delay + reply.delay)
        request.finished = time.monotonic()
        handler.close_connection = True
        if reply.close:
            return
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        for name, value in reply.headers.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(body[:len(body) // 2] if reply.cut else body)


def start(context, *, current=True):
    """Start a fixture API that stops with the scenario.

    Unless current=False (a second server), it becomes context.api and
    context.service, whose request log the shared request steps read.
    """
    api = FixtureAPI()
    context.add_cleanup(api.stop)
    if current:
        context.api = context.service = api
    return api


# Linked companies (features 001 and 002)

def company_name(number):
    """The snapshot name support.company gives this number."""
    return support.company(number)["CompanyName"]


def link_companies(context, awards, *, unlinked=(), titles=None):
    """Load a company snapshot and contract awards with the commands of 001 and 002.

    awards: company number -> number of awards (each linked by company number).
    unlinked: numbers in the snapshot with no contract. titles: ocid -> title.
    context.awards lists the loaded awards as dicts (company_number, ocid,
    award_id, title, buyer, value, date). Calling again reloads the whole set.
    """
    numbers = sorted({*awards, *unlinked})
    support.load_database(context, SNAPSHOT_DATE, [support.company(n) for n in numbers])
    context.linked = dict(awards)
    context.unlinked = tuple(unlinked)
    context.awards, releases = [], []
    for company_index, (number, count) in enumerate(sorted(awards.items()), start=1):
        for index in range(1, count + 1):
            ocid = f"ocds-dq-{number}-{index}"
            item = {
                "company_number": number, "ocid": ocid, "award_id": f"award-{number}-{index}",
                "title": (titles or {}).get(ocid, f"Invented works {number} lot {index}"),
                "buyer": contracts.FIXTURE_BUYER,
                "value": f"{company_index * 10000 + index * 111}.00", "date": "2026-11-20",
            }
            context.awards.append(item)
            supplier_id = f"party-{number}"
            releases.append(contracts.release(
                ocid, f"release-{number}-{index}", "2026-12-01T09:00:00Z",
                title=item["title"], buyer=item["buyer"],
                parties=[contracts.party(supplier_id, company_name(number), coh=number)],
                awards=[contracts.award(
                    item["award_id"], date=f"{item['date']}T00:00:00Z",
                    amount=float(item["value"]),
                    suppliers=[contracts.supplier(supplier_id, company_name(number))])]))
    api = getattr(context, "api", None)
    contracts.start(context, [releases])
    result = contracts.load_contracts(context, SNAPSHOT_DATE, "2026-12-02")
    assert result.returncode == 0, (
        f"setup contracts load exited {result.returncode}: {result.stderr}{result.stdout}")
    if api is not None:
        context.service = api
    linked = {row[0] for row in support.query(
        context, "SELECT company_number FROM supplier_company_links "
                 "WHERE company_number IS NOT NULL")}
    assert linked == set(awards), f"linked companies {linked}, expected {set(awards)}"


def add_linked_company(context, number=NUMBER_3, awards=1):
    """Link one more company to a database made by link_companies."""
    link_companies(context, {**context.linked, number: awards},
                   unlinked=[n for n in context.unlinked if n != number])


# The fixture case

def fixture_case(context, *, appointed_on="2020-01-01", resigned_on=None,
                 disqualified_from="2025-01-01", disqualified_until="2030-01-01",
                 permissions=(), awards=None, unlinked=(), titles=None):
    """The fixture case (see acceptance.feature) on a new fixture API.

    A None date is left out of the response. TS000002 has no officers.
    """
    api = start(context)
    link_companies(context, awards or {NUMBER_1: 1, NUMBER_2: 1}, unlinked=unlinked,
                   titles=titles)
    api.officers[NUMBER_1] = [officer_item(appointed_on=appointed_on, resigned_on=resigned_on)]
    api.officers[NUMBER_2] = []
    api.searches[DIRECTOR_KEY] = [search_item()]
    api.details[DISQUALIFIED_ID] = copy.deepcopy(details(
        disqualifications=[disqualification(disqualified_from, disqualified_until)],
        permissions=permissions))
    return api


# Commands. Each load is appended to context.load_results.

def _run(context, *args, key=KEY):
    return support.run(context, *args, env={KEY_VARIABLE: key})


def _load(context, what, *extra, base_url=None):
    context.load_day = datetime.now(timezone.utc).date()
    result = _run(context, "load", what, "--base-url", base_url or context.api.url, *extra)
    if not hasattr(context, "load_results"):
        context.load_results = []
    context.load_results.append(result)
    return result


def load_officers(context, *extra, base_url=None):
    return _load(context, "officers", *extra, base_url=base_url)


def load_disqualifications(context, *extra, base_url=None):
    return _load(context, "disqualifications", *extra, base_url=base_url)


def load_both(context, *extra):
    """Both loads; context.load_results then holds exactly these two results."""
    context.load_results = []
    load_officers(context, *extra)
    load_disqualifications(context, *extra)
    return context.load_results


def write_report(context, out=REPORT_DIR):
    context.report_dir = out
    return support.run(context, "report", "disqualified", "--out", out)


def assert_succeeded(*results):
    assert results, "no command was run"
    for result in results:
        assert result.returncode == 0, (
            f"{result.args[-6:]} exited {result.returncode}: {result.stderr}{result.stdout}")


# Database and report

def all_rows(context):
    """Every row of every table, load_runs included."""
    tables = [row[0] for row in support.query(
        context, "SELECT table_name FROM information_schema.tables ORDER BY table_name")]
    return {table: support.query(context, f'SELECT * FROM "{table}" ORDER BY ALL')
            for table in tables}


def remember_rows(context):
    """Given-state for "all database rows are unchanged"."""
    context.rows_before = all_rows(context)
    assert context.rows_before.get("load_runs"), "nothing was loaded to compare with"


def csv_rows(context):
    """The rows of disqualified.csv as dicts."""
    path = context.workdir / getattr(context, "report_dir", REPORT_DIR) / "disqualified.csv"
    assert path.is_file(), f"no report file {path.name}"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))
