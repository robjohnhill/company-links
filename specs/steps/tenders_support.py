"""Shared helpers for the tenders step files (design 4.9): the fixture tender
service, release builders and "the fixture tenders".

The service is contracts_support.SearchService on the Find a Tender path, so
context.service, context.services and the request-log and output-check steps
work for both. All data is invented and distinctive.
"""
import contracts_support as contracts
import support

TENDERS_PATH = "/api/1.0/ocdsReleasePackages"
OCID_PREFIX = "ocds-h6vhtk-"


def start(context, pages=((),), **options):
    """A fixture tender service; options are those of contracts_support.start."""
    return contracts.start(context, pages, path=TENDERS_PATH, **options)


def load_tenders(context, date_from, date_to):
    """`links load tenders` against context.service; remembers the range."""
    context.loaded_range = (date_from, date_to)
    return support.run(context, "load", "tenders", "--from", date_from, "--to", date_to,
                       "--base-url", context.service.url)


# Release builders (design 4.9, "Body shape"); a None argument leaves the key out.
# Suppliers of an award are built with supplier().

supplier = contracts.supplier


def party(party_id=None, name=None, *, roles=("supplier",), postcode=None, street=None,
          locality=None, scheme=None, identifier_id=None, contact=None):
    """An entry of parties[]. `contact` is the contactPoint object."""
    identifier = contracts._without_none(scheme=scheme, id=identifier_id)
    entry = contracts.party(party_id, name, roles=roles, postcode=postcode, street=street,
                            identifier=identifier or None)
    if locality is not None:
        entry["address"] = {"locality": locality, **entry.get("address", {})}
    if contact is not None:
        entry["contactPoint"] = contact
    return entry


def award(award_id, *, suppliers=(), status="active", lots=None):
    """An entry of awards[]: no value or date on Find a Tender."""
    return contracts._without_none(
        id=award_id, status=status, relatedLots=None if lots is None else list(lots),
        suppliers=list(suppliers))


def contract(contract_id, award_id, *, signed=None, amount=None, currency="GBP",
             status="active"):
    """An entry of contracts[]; without an amount there is no value object."""
    value = None
    if amount is not None:
        value = contracts._without_none(amount=amount, currency=currency)
    return contracts._without_none(
        id=contract_id, awardID=award_id, status=status, dateSigned=signed, value=value)


def release(ocid, release_id, date=None, *, awards=(), contract_entries=(), parties=(),
            title=None, buyer=None):
    """One release; `ocid` is given without the Find a Tender prefix."""
    built = contracts.release(
        None if ocid is None else f"{OCID_PREFIX}{ocid}", release_id, date,
        awards=awards, parties=parties, title=title)
    if buyer is not None:
        built["buyer"] = {"id": "party-ft-buyer", "name": buyer}
    built["contracts"] = list(contract_entries)
    return built


# The fixture tenders: 2 pages, 3 active awards with contracts, 1 unsuccessful
# award and 4 awarded suppliers, one for each form of identifier.

FIXTURE_FROM = "2026-12-01"
FIXTURE_TO = "2026-12-02"
FIXTURE_BUYER = "Merlinfen Invented District Council"
# Scheme GB-COH.
BY_NUMBER = {"id": "party-ft-stork", "name": "Storkquill Invented Ltd",
             "postcode": "ZZ3 7TX", "scheme": "GB-COH", "identifier_id": "TS000201"}
# Another scheme.
OTHER_SCHEME = {"id": "party-ft-bittern", "name": "Bitternquill Invented Ltd",
                "postcode": "ZZ4 7TX", "scheme": "GB-CHC", "identifier_id": "88000201"}
# No identifier.
NO_ID = {"id": "party-ft-marten", "name": "Martenquill Invented Ltd", "postcode": "ZZ5 7TX"}
# An identifier with no scheme, shaped like a company number.
NO_SCHEME = {"id": "party-ft-plover", "name": "Ploverquill Invented Ltd",
             "postcode": "ZZ6 7TX", "identifier_id": "99000201"}


def fixture_companies():
    """Snapshot rows linking three fixture suppliers (company_number, name_postcode,
    unlabelled_number); NO_ID stays unmatched."""
    return [
        support.company("TS000201", CompanyName="GREBEQUILL INVENTED LTD",
                        **{"RegAddress.PostCode": "ZZ7 7TX"}),
        support.company("TS000202", CompanyName=OTHER_SCHEME["name"].upper(),
                        **{"RegAddress.PostCode": OTHER_SCHEME["postcode"]}),
        support.company(NO_SCHEME["identifier_id"], CompanyName=NO_SCHEME["name"].upper(),
                        **{"RegAddress.PostCode": "ZZ8 7TX"}),
    ]


def _fixture_release(number, title, amount, *suppliers):
    award_id = f"award-ft-{number}"
    parties = [party("party-ft-buyer", FIXTURE_BUYER, roles=("buyer",))]
    parties += [party(s["id"], s["name"], postcode=s["postcode"], scheme=s.get("scheme"),
                      identifier_id=s.get("identifier_id")) for s in suppliers]
    return release(
        f"fx-{number}", f"release-ft-{number}", "2026-12-01T09:00:00Z",
        title=title, buyer=FIXTURE_BUYER, parties=parties,
        awards=[award(award_id, lots=["1"],
                      suppliers=[supplier(s["id"], s["name"]) for s in suppliers])],
        contract_entries=[contract(f"contract-ft-{number}", award_id,
                                   signed="2026-11-20T00:00:00Z", amount=amount)])


def fixture_pages(*, other_scheme=OTHER_SCHEME, no_id=NO_ID):
    """The fixture tenders. A scenario may replace a supplier; the counts stay."""
    unsuccessful = release(
        "fx-dunlin", "release-ft-dunlin", "2026-12-01T09:00:00Z",
        title="Invented dunlinquill survey", buyer=FIXTURE_BUYER,
        awards=[award("award-ft-dunlin", status="unsuccessful", lots=["1"])])
    return [
        [_fixture_release("teal", "Invented tealquill cleaning", 38123.45,
                          BY_NUMBER, other_scheme),
         _fixture_release("rail", "Invented railquill catering", 39234.56, no_id)],
        [_fixture_release("swift", "Invented swiftquill repairs", 41345.67, NO_SCHEME),
         unsuccessful],
    ]


def load_fixture_tenders(context):
    """Given-state: the fixture tenders loaded from a new service (context.service)."""
    start(context, fixture_pages())
    result = load_tenders(context, FIXTURE_FROM, FIXTURE_TO)
    assert result.returncode == 0, (
        f"setup tenders load exited {result.returncode}: {result.stderr}{result.stdout}")
