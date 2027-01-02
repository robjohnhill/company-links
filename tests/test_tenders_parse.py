"""Find a Tender releases: parsing."""
import unittest
from dataclasses import astuple
from datetime import date, datetime
from decimal import Decimal

from links.contracts.parse import Award, Supplier
from links.tenders.parse import parse_release


def release(*awards, **fields):
    return {"ocid": "ocds-test-1", "id": "rel-1", "date": "2026-12-01T09:00:00Z",
            "awards": list(awards), **fields}


def contract(amount=100, currency="GBP", signed=None, award_id="a1", **fields):
    value = {}
    if amount is not None:
        value["amount"] = amount
    if currency is not None:
        value["currency"] = currency
    entry = {"id": "c", "awardID": award_id, "value": value, **fields}
    if signed is not None:
        entry["dateSigned"] = signed
    return entry


def one_award(*contracts, award=None, **fields) -> Award:
    awards, rejected = parse_release(release(
        award or {"id": "a1"}, contracts=list(contracts), **fields))
    assert len(awards) == 1 and rejected == 0, (awards, rejected)
    return awards[0]


def value_of(*contracts):
    award = one_award(*contracts)
    return award.value_amount, award.value_currency


class AwardTests(unittest.TestCase):
    # REQ-FTS-009, REQ-FTS-016
    def test_all_fields(self):
        award = one_award(
            contract("10.50", signed="2026-11-20T00:00:00Z"),
            award={"id": "a1", "status": "active", "title": "Invented award",
                   "relatedLots": ["1"], "suppliers": [{"id": "p1"}]},
            tender={"title": "Invented cleaning"},
            buyer={"name": "Invented Borough Council"},
            parties=[{"id": "p1", "name": "Invented Widgets Ltd",
                      "roles": ["supplier"],
                      "identifier": {"scheme": "GB-COH", "id": "TS000001"},
                      "address": {"postalCode": "ZZ1 1ZZ"}}])
        self.assertEqual(award, Award(
            "ocds-test-1", "a1", "rel-1", datetime(2026, 12, 1, 9),
            "Invented cleaning", "Invented Borough Council", "active",
            date(2026, 11, 20), Decimal("10.50"), "GBP",
            (Supplier("p1", "Invented Widgets Ltd", "ZZ1 1ZZ", "GB-COH",
                      "TS000001", "TS000001", False),), '["1"]'))

    # REQ-FTS-009, REQ-FTS-012, REQ-FTS-014
    def test_award_own_value_and_date_are_ignored(self):
        award = one_award(award={"id": "a1", "date": "2026-11-01",
                                 "value": {"amount": 5, "currency": "GBP"},
                                 "title": "Invented award"})
        self.assertEqual((award.award_date, award.value_amount,
                          award.value_currency, award.title, award.status),
                         (None, None, None, "Invented award", None))

    # REQ-FTS-015
    def test_unsuccessful_award_is_returned(self):
        award = one_award(award={"id": "a1", "status": "unsuccessful"})
        self.assertEqual(award.status, "unsuccessful")

    # REQ-FTS-018
    def test_award_without_id_or_ocid_is_rejected(self):
        awards, rejected = parse_release(release({}, "junk", {"id": "a1"}))
        self.assertEqual(([a.award_id for a in awards], rejected), (["a1"], 2))
        data = release({"id": "a1"}, {"id": "a2"})
        del data["ocid"]
        self.assertEqual(parse_release(data), ([], 2))

    # REQ-FTS-009
    def test_first_entry_of_a_repeated_award_id_wins(self):
        awards, rejected = parse_release(release(
            {"id": "a1", "status": "active"}, {"id": "a1", "status": "cancelled"}))
        self.assertEqual(([a.status for a in awards], rejected), (["active"], 0))

    # REQ-FTS-009
    def test_unexpected_types_are_not_errors(self):
        self.assertEqual(parse_release({}), ([], 0))
        award = one_award(award={"id": "a1", "suppliers": "x"}, parties={},
                          tender=[], buyer="x")
        self.assertEqual((award.title, award.buyer_name, award.suppliers),
                         (None, None, ()))
        awards, _ = parse_release(release({"id": "a1"}, contracts="x"))
        self.assertIsNone(awards[0].value_amount)


class ContractDateAndValueTests(unittest.TestCase):
    # REQ-FTS-012
    def test_earliest_readable_date_signed_as_written(self):
        award = one_award(contract(signed="not a date"),
                          contract(signed="2026-11-20T23:30:00-05:00"),
                          contract(signed="2026-12-01"), contract())
        self.assertEqual(award.award_date, date(2026, 11, 20))
        self.assertIsNone(one_award(contract(signed="soon")).award_date)

    # REQ-FTS-012, REQ-FTS-013
    def test_contracts_for_another_award_are_ignored(self):
        award = one_award(
            contract(1, signed="2026-11-20"),
            contract(2, "EUR", signed="2026-01-01", award_id="a2"),
            contract(None, signed="2026-01-02", award_id=None))
        self.assertEqual((award.award_date, award.value_amount,
                          award.value_currency),
                         (date(2026, 11, 20), Decimal("1.00"), "GBP"))

    # REQ-FTS-013
    def test_numeric_award_id_and_contract_status(self):
        award = one_award(contract(3, award_id=7, status="cancelled"),
                          award={"id": "7"})
        self.assertEqual(award.value_amount, Decimal("3.00"))

    # REQ-FTS-013
    def test_each_amount_is_rounded_half_up_before_the_sum(self):
        self.assertEqual(value_of(contract(Decimal("0.005")), contract("0.005")),
                         (Decimal("0.02"), "GBP"))

    # REQ-FTS-014
    def test_no_value(self):
        cases = {"no contract": (),
                 "mixed currencies": (contract(), contract(currency="EUR")),
                 "no amount": (contract(), contract(amount=None)),
                 "unreadable amount": (contract(), contract(amount="many")),
                 "no currency": (contract(), contract(currency=None)),
                 "no value": (contract(), {"awardID": "a1"})}
        for name, contracts in cases.items():
            with self.subTest(name):
                self.assertEqual(value_of(*contracts), (None, None))

    # REQ-FTS-013
    def test_sum_too_large_to_store(self):
        half = "5000000000000000"
        self.assertEqual(value_of(contract(half), contract(half)), (None, "GBP"))
        self.assertEqual(value_of(contract("-" + half), contract("-" + half)),
                         (None, "GBP"))
        self.assertEqual(value_of(contract(half), contract("4999999999999999.99")),
                         (Decimal("9999999999999999.99"), "GBP"))


class LotTests(unittest.TestCase):
    # REQ-FTS-034
    def test_lots_are_distinct_and_sorted_as_strings(self):
        def lots(**award):
            return one_award(award={"id": "a1", **award}).related_lots

        self.assertEqual(lots(relatedLots=["2", "10", 2, "", None, {}]),
                         '["10","2"]')
        self.assertEqual(lots(), "[]")
        self.assertEqual(lots(relatedLots="1"), "[]")
        self.assertEqual(lots(relatedLots=[]), "[]")


class PersonalDataTests(unittest.TestCase):
    # REQ-FTS-017
    def test_no_contact_point_or_street_address_survives(self):
        party = {"id": "p1", "name": "Invented Widgets Ltd", "roles": ["supplier"],
                 "contactPoint": {"name": "Zed Person", "email": "zed@example.test",
                                  "telephone": "00000 000000"},
                 "address": {"streetAddress": "99 Invented Road, ZZ9 9ZZ",
                             "locality": "Invented Town"}}
        buyer = {"id": "b1", "roles": ["buyer"], "name": "Invented Council",
                 "contactPoint": party["contactPoint"]}
        award = one_award(award={"id": "a1", "suppliers": [{"id": "p1"}]},
                          parties=[buyer, party])
        self.assertEqual(award.suppliers[0].postcode, "ZZ9 9ZZ")
        text = repr(astuple(award))
        for secret in ("Zed Person", "zed@example.test", "00000 000000",
                       "Invented Road"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
