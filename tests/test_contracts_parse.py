import unittest
from datetime import date, datetime
from decimal import Decimal

from links.contracts.parse import Award, Supplier, parse_release, rank


def release(*awards, **fields):
    return {"ocid": "ocds-test-1", "id": "rel-1", "date": "2026-12-01T09:00:00Z",
            "awards": list(awards), **fields}


def party(party_id="p1", name="Invented Widgets Ltd", roles=("supplier",), **fields):
    entry = {"name": name, "roles": list(roles), **fields}
    if party_id is not None:
        entry["id"] = party_id
    return entry


def one_award(data) -> Award:
    awards, rejected = parse_release(data)
    assert len(awards) == 1 and rejected == 0, (awards, rejected)
    return awards[0]


def suppliers_of(entries, parties):
    return one_award(release({"id": "a1", "suppliers": entries},
                             parties=parties)).suppliers


class AwardTests(unittest.TestCase):
    # REQ-CON-010, REQ-CON-011
    def test_all_fields(self):
        data = release(
            {"id": "a1", "status": "active", "date": "2026-11-20T00:00:00Z",
             "title": "Invented award title",
             "value": {"amount": 12500.50, "currency": "GBP"},
             "suppliers": [{"id": "p1", "name": "Invented other spelling"}]},
            tender={"title": "Invented cleaning"},
            buyer={"name": "Invented Borough Council"},
            parties=[party(address={"postalCode": "ZZ1 1ZZ",
                                    "streetAddress": "1 Invented Road"},
                           identifier={"scheme": "GB-COH", "id": "TS000001"})])
        self.assertEqual(one_award(data), Award(
            "ocds-test-1", "a1", "rel-1", datetime(2026, 12, 1, 9), "Invented cleaning",
            "Invented Borough Council", "active", date(2026, 11, 20),
            Decimal("12500.50"), "GBP",
            (Supplier("p1", "Invented Widgets Ltd", "ZZ1 1ZZ", "GB-COH",
                      "TS000001", "TS000001", False),)))

    # REQ-CON-010
    def test_fallbacks_and_missing_fields(self):
        data = release(
            {"id": "a1", "title": "Invented supply"},
            parties=[party("b1", "Invented Borough Council", ["buyer"]),
                     party("b2", "Invented Other Council", ["buyer"])])
        award = one_award(data)
        self.assertEqual(award.title, "Invented supply")
        self.assertEqual(award.buyer_name, "Invented Borough Council")
        self.assertEqual(
            (award.status, award.award_date, award.value_amount,
             award.value_currency, award.suppliers),
            (None, None, None, None, ()))

    # REQ-CON-010: unexpected types are absent, numbers become strings.
    def test_unexpected_types(self):
        data = {"ocid": 7, "id": True, "tender": "x", "buyer": [], "parties": {},
                "awards": [{"id": 3, "status": "", "title": {}, "value": 5,
                            "suppliers": "x"}]}
        self.assertEqual(one_award(data), Award(
            "7", "3", None, None, None, None, None, None, None, None, ()))
        self.assertEqual(parse_release(release(awards={"id": "a1"})), ([], 0))
        self.assertEqual(parse_release({}), ([], 0))

    # REQ-CON-017
    def test_rejected_awards(self):
        awards, rejected = parse_release(
            release({"id": "a1"}, {}, {"id": ""}, "not an object"))
        self.assertEqual([a.award_id for a in awards], ["a1"])
        self.assertEqual(rejected, 3)
        self.assertEqual(parse_release(release({"id": "a1"}, {"id": "a2"}, ocid=None)),
                         ([], 2))

    # REQ-CON-011
    def test_repeated_award_id_keeps_the_first(self):
        award = one_award(release({"id": "a1", "status": "active"},
                                  {"id": "a1", "status": "cancelled"}))
        self.assertEqual(award.status, "active")

    # REQ-CON-010
    def test_award_date_is_the_date_as_written(self):
        cases = {"2026-11-20T23:30:00-05:00": date(2026, 11, 20),
                 "2026-11-20": date(2026, 11, 20),
                 "2026-02-30T00:00:00Z": None, "20/11/2026": None, "20261120": None,
                 None: None, 20261120: None}
        for text, expected in cases.items():
            with self.subTest(text=text):
                award = one_award(release({"id": "a1", "date": text}))
                self.assertEqual(award.award_date, expected)

    # REQ-CON-010
    def test_amounts(self):
        cases = [
            (12500.5, "12500.50"), (100, "100.00"), ("0.125", "0.13"),
            ("-0.125", "-0.13"), (2.675, "2.68"), (" 7 ", "7.00"),
            (Decimal("1234567890123456.78"), "1234567890123456.78"),
            ("9999999999999999.99", "9999999999999999.99"),
            ("9999999999999999.995", None), (10 ** 16, None), (-(10 ** 16), None),
            ("1e999999999", None), ("1e-999999999", "0.00"),
            (float("nan"), None), (float("inf"), None), ("NaN", None),
            ("1_000", None), ("12,500", None), ("", None), (True, None),
            (None, None), ([1], None),
        ]
        for amount, expected in cases:
            with self.subTest(amount=amount):
                award = one_award(release(
                    {"id": "a1", "value": {"amount": amount, "currency": "GBP"}}))
                self.assertEqual(
                    None if award.value_amount is None else str(award.value_amount),
                    expected)
                self.assertEqual(award.value_currency, "GBP")


class SupplierTests(unittest.TestCase):
    # REQ-CON-012
    def test_no_party_keeps_the_name(self):
        self.assertEqual(
            suppliers_of([{"id": "s9", "name": "Invented Ghost Ltd"}], [party()]),
            (Supplier("s9", "Invented Ghost Ltd", None, None, None, None, False),))

    # REQ-CON-029
    def test_no_id_takes_the_one_supplier_party_of_the_same_name(self):
        (supplier,) = suppliers_of(
            [{"name": "Invented Widgets Ltd"}],
            [party("b1", roles=["buyer"]),
             party("p1", address={"postalCode": "ZZ1 1ZZ"})])
        self.assertEqual(
            (supplier.supplier_id, supplier.postcode, supplier.generated),
            ("p1", "ZZ1 1ZZ", False))

    # REQ-CON-030
    def test_no_id_and_no_single_party_generates_an_id(self):
        cases = {
            "no party": [],
            "name differs": [party(name="INVENTED WIDGETS LTD")],
            "not a supplier": [party(roles=["buyer"])],
            "two parties": [party("p1"), party("p2")],
            "party without id": [party(None)],
            "one of two without id": [party("p1"), party(None)],
        }
        for label, parties in cases.items():
            with self.subTest(label):
                suppliers = suppliers_of(
                    ["not an object", {"name": "Invented Widgets Ltd"}], parties)
                self.assertEqual(suppliers, (Supplier(
                    "ocds-test-1/a1/2", "Invented Widgets Ltd",
                    None, None, None, None, True),))

    # REQ-CON-011
    def test_repeated_supplier_id_keeps_the_first(self):
        (supplier,) = suppliers_of(
            [{"id": "s9", "name": "Invented First"},
             {"id": "s9", "name": "Invented Second"}], [])
        self.assertEqual(supplier.name, "Invented First")

    # REQ-CON-011, REQ-CON-029
    def test_two_no_id_entries_resolving_to_one_party(self):
        suppliers = suppliers_of([{"name": "Invented Widgets Ltd"}] * 2, [party()])
        self.assertEqual([s.supplier_id for s in suppliers], ["p1"])

    # REQ-CON-013
    def test_coh_number(self):
        cases = [
            ("1234", "00001234"), (1234, "00001234"),
            (" gb-coh-ts000001 ", "TS000001"), ("TS000002", "TS000002"),
            ("123456789", "123456789"), ("GB-COH-", None), ("", None),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                (supplier,) = suppliers_of(
                    [{"id": "p1"}],
                    [party(identifier={"scheme": "GB-COH", "id": value})])
                self.assertEqual(supplier.coh_number, expected)

    # REQ-CON-013
    def test_first_usable_gb_coh_entry_wins(self):
        (supplier,) = suppliers_of([{"id": "p1"}], [party(
            identifier={"scheme": "GB-SRS", "id": "1234"},
            additionalIdentifiers=[
                "x", {"scheme": "gb-coh", "id": "TS000009"},
                {"scheme": "GB-COH", "id": " "},
                {"scheme": "GB-COH", "id": "TS000002"},
                {"scheme": "GB-COH", "id": "TS000003"}])])
        self.assertEqual(supplier.coh_number, "TS000002")
        self.assertEqual((supplier.identifier_scheme, supplier.identifier_id),
                         ("GB-SRS", "1234"))


class PostcodeTests(unittest.TestCase):
    def postcode(self, **address):
        (supplier,) = suppliers_of([{"id": "p1"}], [party(address=address)])
        return supplier.postcode

    def check(self, cases):
        for street, expected in cases.items():
            with self.subTest(street=street):
                self.assertEqual(self.postcode(streetAddress=street), expected)

    # REQ-CON-042
    def test_every_outward_form_case_and_spacing(self):
        forms = ("Z1 1ZZ", "Z11 1ZZ", "Z1A 1ZZ", "ZZ1 1ZZ", "ZZ11 1ZZ", "ZZ1A 1ZZ",
                 "zz1a 1Zz", "ZZ11ZZ", "zz11zz")
        self.check({f"1 Invented Road, {form}, Exampleland": form for form in forms})
        self.check({"ZZ1 1ZZ": "ZZ1 1ZZ"})

    # REQ-CON-042
    def test_only_one_ordinary_space(self):
        self.check({f"1 Invented Road ZZ1{gap}1ZZ": None
                    for gap in ("  ", "\t", "\n", "\u00a0")})

    # REQ-CON-042
    def test_must_not_touch_a_letter_or_digit(self):
        self.check({street: None for street in (
            "Unit REFZZ1 1ZZ", "Unit 9ZZ1 1ZZ", "Unit ZZ1 1ZZA", "Unit ZZ1 1ZZ9",
            "Unit \u00e9ZZ1 1ZZ", "Unit ZZ1 1ZZ\u00e9", "Unit ZZ1 1ZZ\u0663",
            "1 Invented Road, ZZ1", "")})
        self.check({street: "ZZ1 1ZZ" for street in (
            "_ZZ1 1ZZ_", "(ZZ1 1ZZ).", "Unit-ZZ1 1ZZ-Exampletown")})

    # REQ-CON-042
    def test_last_of_several(self):
        self.check({"PO Box ZZ1 1ZZ, Exampletown, ZZ2 2ZZ": "ZZ2 2ZZ"})

    # REQ-CON-042
    def test_street_address_missing_or_not_text(self):
        for address in ({}, {"streetAddress": 7}, {"streetAddress": ["ZZ1 1ZZ"]},
                        {"postalCode": "", "locality": "ZZ1 1ZZ"}):
            with self.subTest(address=address):
                self.assertIsNone(self.postcode(**address))

    # REQ-CON-042
    def test_postal_code_wins_unless_missing_or_empty(self):
        cases = {"ZZ1 1ZZ": "ZZ1 1ZZ", "99999": "99999", "  ": "  ", 99999: "99999",
                 "": "ZZ2 2ZZ", None: "ZZ2 2ZZ"}
        for postal_code, expected in cases.items():
            with self.subTest(postal_code=postal_code):
                self.assertEqual(
                    self.postcode(postalCode=postal_code,
                                  streetAddress="1 Invented Road, ZZ2 2ZZ"),
                    expected)


class RankTests(unittest.TestCase):
    # REQ-CON-016
    def test_timestamps_are_utc_and_need_a_time(self):
        cases = {
            "2026-12-01T09:00:00Z": datetime(2026, 12, 1, 9),
            "2026-12-01T09:00": datetime(2026, 12, 1, 9),
            "2026-12-01T09:00:00.5+01:00": datetime(2026, 12, 1, 8, 0, 0, 500000),
            "2026-12-01T00:30:00+0100": datetime(2026, 11, 30, 23, 30),
            # REQ-CON-032: unreadable
            "2026-12-01": None, "not a date": None, "2026-13-01T00:00:00Z": None,
            "0001-01-01T00:00:00+01:00": None, "": None, None: None, 5: None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                award = one_award(release({"id": "a1"}, date=text))
                self.assertEqual(award.release_date, expected)

    # REQ-CON-016, REQ-CON-032, REQ-CON-033
    def test_rank_order(self):
        early, late = datetime(2026, 12, 1, 9), datetime(2026, 12, 1, 17)
        ascending = [
            rank(None, None), rank(None, ""), rank(None, "rel-1"),
            rank(None, "rel-2"), rank(datetime.min, None),
            rank(early, "rel-9"), rank(late, None), rank(late, "rel-1"),
            rank(late, "rel-10"), rank(late, "rel-9"),
        ]
        self.assertEqual(sorted(ascending), ascending)
        self.assertEqual(len(set(ascending)), len(ascending))
        self.assertEqual(rank(late, "rel-1"), rank(late, "rel-1"))


if __name__ == "__main__":
    unittest.main()
