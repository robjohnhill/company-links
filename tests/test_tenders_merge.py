"""Merge plan of a tenders load (feature 004). All data is invented."""
import unittest
from datetime import date, datetime
from decimal import Decimal
from itertools import permutations

from links.contracts.parse import rank
from links.tenders.merge import Copy, Plan, plan_load

OCID = "ocds-test-0001"


def content(names=("ALPHA TEST",), lots='["1"]', day=date(2026, 11, 20),
            amount=Decimal("100.00"), currency="GBP"):
    return (frozenset(names), lots, day, amount, currency)


def copy(award_id, release=1, *, ocid=OCID, unsuccessful=False, **fields):
    """An award of release `rel-<n>`, dated day n of December 2026."""
    return Copy(key=(ocid, award_id),
                release_id=fields.pop("release_id", f"rel-{release}"),
                release_date=fields.pop("release_date",
                                        datetime(2026, 12, release, 9)),
                unsuccessful=unsuccessful, content=content(**fields))


def keys(*award_ids):
    return frozenset((OCID, award_id) for award_id in award_ids)


def load(stored, incoming):
    """Apply one result to `stored` (copies by key) as the load module does."""
    best = {}
    for item in incoming:
        held = best.get(item.key)
        if held is None or (rank(item.release_date, item.release_id)
                            > rank(held.release_date, held.release_id)):
            best[item.key] = item
    plan = plan_load(list(stored.values()), list(best.values()))
    after = {key: item for key, item in stored.items() if key not in plan.delete}
    assert not plan.write & after.keys(), "a written key is still stored"
    after.update((key, best[key]) for key in plan.write)
    return after, plan


class RankTests(unittest.TestCase):
    # REQ-FTS-019
    def test_nothing_incoming(self):
        nothing = Plan(frozenset(), frozenset(), 0, 0, 0)
        self.assertEqual(plan_load([], []), nothing)
        self.assertEqual(plan_load([copy("a1")], []), nothing)

    # REQ-FTS-010, REQ-FTS-011
    def test_higher_or_equal_rank_replaces_the_stored_copy(self):
        for release in (1, 2):
            with self.subTest(release=release):
                plan = plan_load([copy("a1", 1)],
                                 [copy("a1", release, lots='["9"]')])
                self.assertEqual(plan, Plan(keys("a1"), keys("a1"), 1, 0, 0))

    # REQ-FTS-010: kept, but still counted as an award of the result
    def test_lower_rank_does_not_replace_the_stored_copy(self):
        plan = plan_load([copy("a1", 2)], [copy("a1", 1, lots='["9"]')])
        self.assertEqual(plan, Plan(frozenset(), frozenset(), 1, 0, 0))

    # REQ-FTS-010
    def test_missing_date_ranks_oldest_and_ties_go_to_the_greatest_id(self):
        dated = copy("a1", 1)
        undated = copy("a1", release_id="rel-9", release_date=None)
        greater = copy("a1", 1, release_id="rel-2")
        self.assertFalse(plan_load([dated], [undated]).write)
        self.assertTrue(plan_load([undated], [dated]).write)
        self.assertTrue(plan_load([dated], [greater]).write)
        self.assertFalse(plan_load([greater], [dated]).write)

    # REQ-FTS-011
    def test_other_stored_awards_are_left_alone(self):
        plan = plan_load([copy("a1", 1), copy("a2", 1, lots='["2"]')],
                         [copy("a1", 2)])
        self.assertEqual(plan.delete, keys("a1"))


class UnsuccessfulTests(unittest.TestCase):
    # REQ-FTS-015, REQ-FTS-019
    def test_counted_and_not_written(self):
        plan = plan_load([], [copy("a1", unsuccessful=True),
                              copy("a2", lots='["2"]')])
        self.assertEqual(plan.write, keys("a2"))
        self.assertEqual((plan.rows, plan.unsuccessful, plan.republished),
                         (1, 1, 0))

    # REQ-FTS-015
    def test_higher_ranked_unsuccessful_removes_the_stored_copy(self):
        plan = plan_load([copy("a1", 1)], [copy("a1", 2, unsuccessful=True)])
        self.assertEqual(plan, Plan(keys("a1"), frozenset(), 0, 1, 0))

    # REQ-FTS-015
    def test_lower_ranked_unsuccessful_leaves_the_stored_copy(self):
        plan = plan_load([copy("a1", 2)], [copy("a1", 1, unsuccessful=True)])
        self.assertEqual(plan, Plan(frozenset(), frozenset(), 0, 1, 0))

    # REQ-FTS-015, REQ-FTS-032
    def test_unsuccessful_award_republishes_nothing(self):
        plan = plan_load([copy("a1", 1)], [copy("a2", 2, unsuccessful=True)])
        self.assertEqual(plan, Plan(keys("a2"), frozenset(), 0, 1, 0))


class RepublicationTests(unittest.TestCase):
    # REQ-FTS-032, REQ-FTS-019
    def test_in_one_result(self):
        plan = plan_load([], [copy("a1", 1), copy("a2", 2)])
        self.assertEqual(plan.write, keys("a2"))
        self.assertEqual((plan.rows, plan.republished), (1, 1))

    # REQ-FTS-032, REQ-FTS-019
    def test_stored_older_copy_is_removed(self):
        plan = plan_load([copy("a1", 1)], [copy("a2", 2)])
        self.assertEqual(plan, Plan(keys("a1", "a2"), keys("a2"), 1, 0, 1))

    # REQ-FTS-032, REQ-FTS-019
    def test_incoming_older_copy_is_not_written(self):
        after, plan = load({(OCID, "a2"): copy("a2", 2)}, [copy("a1", 1)])
        self.assertEqual(after.keys(), keys("a2"))
        self.assertEqual((plan.write, plan.rows, plan.republished),
                         (frozenset(), 0, 1))

    # REQ-FTS-032
    def test_any_differing_field_keeps_both(self):
        for field in ({"names": ("BETA TEST",)}, {"lots": "[]"},
                      {"day": date(2026, 11, 21)}, {"day": None},
                      {"amount": Decimal("100.01")}, {"amount": None},
                      {"currency": "EUR"}, {"currency": None}):
            with self.subTest(**field):
                plan = plan_load([copy("a1", 1)], [copy("a2", 2, **field)])
                self.assertEqual(plan, Plan(keys("a2"), keys("a2"), 1, 0, 0))

    # REQ-FTS-032
    def test_another_ocid_is_never_a_republication(self):
        plan = plan_load([], [copy("a1", 1), copy("a2", 2, ocid="ocds-test-2")])
        self.assertEqual((len(plan.write), plan.republished), (2, 0))

    # REQ-FTS-032: null equals null
    def test_nulls_and_suppliers_without_a_name_are_equal(self):
        for names in ((), ("",)):
            with self.subTest(names=names):
                empty = {"names": names, "day": None, "amount": None,
                         "currency": None}
                plan = plan_load([], [copy("a1", 1, **empty),
                                      copy("a2", 2, **empty)])
                self.assertEqual((plan.write, plan.republished), (keys("a2"), 1))

    # REQ-FTS-032: no supplier differs from one supplier with no name
    def test_no_supplier_differs_from_a_nameless_one(self):
        plan = plan_load([], [copy("a1", 1, names=()), copy("a2", 2, names=("",))])
        self.assertEqual(plan.republished, 0)

    # REQ-FTS-032, REQ-FTS-033
    def test_null_release_id(self):
        unnamed = copy("a1", 1, release_id=None)
        twin = copy("a2", 1, release_id=None)
        self.assertEqual(plan_load([unnamed], [copy("a2", 1)]).republished, 1)
        self.assertEqual(plan_load([], [unnamed, twin]).write, keys("a1", "a2"))

    # REQ-FTS-033
    def test_equal_content_within_one_release_is_kept(self):
        plan = plan_load([], [copy("a1", 1), copy("a2", 1)])
        self.assertEqual((plan.write, plan.rows, plan.republished),
                         (keys("a1", "a2"), 2, 0))

    # REQ-FTS-032, REQ-FTS-033
    def test_higher_release_replaces_every_identical_award_of_an_older_one(self):
        after, plan = load({(OCID, "a1"): copy("a1", 1),
                            (OCID, "a2"): copy("a2", 1)},
                           [copy("a3", 2), copy("a4", 2)])
        self.assertEqual(after.keys(), keys("a3", "a4"))
        self.assertEqual((plan.rows, plan.republished), (2, 2))

    # REQ-FTS-032: the republishing copy need not be the highest-ranked one
    def test_release_id_used_again_at_a_later_date(self):
        plan = plan_load([], [copy("a1", 1), copy("a2", 2),
                              copy("a3", 3, release_id="rel-1")])
        self.assertEqual((plan.write, plan.republished), (keys("a3"), 2))

    # REQ-FTS-010, REQ-FTS-032: the stored copy of a1 wins, then is removed
    def test_stored_copy_outranks_incoming_and_is_republished(self):
        plan = plan_load([copy("a1", 2)], [copy("a1", 1), copy("a2", 3)])
        self.assertEqual(plan, Plan(keys("a1", "a2"), keys("a2"), 1, 0, 1))

    # REQ-FTS-011, REQ-FTS-019
    def test_loading_again_gives_the_same_awards_and_counts(self):
        result = [copy("a1", 1), copy("a2", 2), copy("a3", 2, lots="[]"),
                  copy("a4", 2, unsuccessful=True)]
        first, _ = load({}, result)
        second, plan = load(first, result)
        self.assertEqual(second, first)
        self.assertEqual(second.keys(), keys("a2", "a3"))
        self.assertEqual((plan.rows, plan.unsuccessful, plan.republished),
                         (2, 1, 1))


class LoadOrderTests(unittest.TestCase):
    # REQ-FTS-010, REQ-FTS-032, REQ-FTS-033
    def test_every_load_order_of_three_releases(self):
        cases = {
            "republished twice": (
                [[copy("a1", 1)], [copy("a2", 2)], [copy("a3", 3)]],
                keys("a3")),
            "same award id": (
                [[copy("a1", 1)], [copy("a1", 2)], [copy("a1", 3)]],
                keys("a1")),
            "twins in the newest": (
                [[copy("a1", 1)], [copy("b1", 2, lots="[]")],
                 [copy("a2", 3), copy("a3", 3)]],
                keys("a2", "a3", "b1")),
        }
        for name, (releases, expected) in cases.items():
            newest = {item.key: item for release in releases for item in release}
            wanted = {key: newest[key] for key in expected}
            for order in permutations(releases):
                with self.subTest(name, order=[r[0].release_id for r in order]):
                    one_by_one = {}
                    for release in order:
                        one_by_one, _ = load(one_by_one, release)
                    self.assertEqual(one_by_one, wanted)
                    together, _ = load({}, [i for r in order for i in r])
                    self.assertEqual(together, wanted)


if __name__ == "__main__":
    unittest.main()
