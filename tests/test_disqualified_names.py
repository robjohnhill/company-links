import unittest

from links.disqualified.names import (disqualified_name_key, officer_name_key,
                                      person_name_key)


class PersonNameKeyTests(unittest.TestCase):
    # REQ-DISQ-017
    def test_cases(self):
        for text, expected in (
            ("Alex Quinn Sample", "ALEX QUINN SAMPLE"),
            ("  Alex \t\n Quinn\u00a0 Sample ", "ALEX QUINN SAMPLE"),
            ("Anne-Marie Sample\u2013Test", "ANNE MARIE SAMPLE TEST"),
            ("Sam O'Invented", "SAM OINVENTED"),
            ("Sam O\u2019Invented", "SAM OINVENTED"),
            ("A. B. Sample (Dr) & Co/Test_1", "A B SAMPLE DR COTEST1"),
            ("Zo\u00eb Ren\u00e9 Sample", "ZO\u00cb REN\u00c9 SAMPLE"),
            # Composed and decomposed accents give one key.
            ("Zoe\u0308 Sample", "ZO\u00cb SAMPLE"),
            # A combining mark with no composed form is kept.
            ("Q\u0301 Sample", "Q\u0301 SAMPLE"),
        ):
            with self.subTest(text=text):
                self.assertEqual(person_name_key(text), expected)

    # REQ-DISQ-030
    def test_nothing_left_is_null(self):
        for text in (None, "", "   ", "-", "'.,()"):
            with self.subTest(text=text):
                self.assertIsNone(person_name_key(text))


class OfficerNameKeyTests(unittest.TestCase):
    # REQ-DISQ-017, REQ-DISQ-020
    def test_cases(self):
        for name, expected in (
            ("SAMPLE, Alex Quinn", "ALEX QUINN SAMPLE"),
            ("SAMPLE-TEST, Alex", "ALEX SAMPLE TEST"),
            # Two commas: the text after the second is not part of the name.
            ("SAMPLE, Alex Quinn, Dr", "ALEX QUINN SAMPLE"),
            ("SAMPLE, Alex, Dr, OBE", "ALEX SAMPLE"),
            # No comma: used as written.
            ("Invented Holdings Ltd", "INVENTED HOLDINGS LTD"),
            ("SAMPLE,", "SAMPLE"),
            (", Alex", "ALEX"),
        ):
            with self.subTest(name=name):
                self.assertEqual(officer_name_key(name), expected)

    # REQ-DISQ-030
    def test_no_name_is_null(self):
        for name in (None, "", ",", " , , Dr"):
            with self.subTest(name=name):
                self.assertIsNone(officer_name_key(name))


class DisqualifiedNameKeyTests(unittest.TestCase):
    # REQ-DISQ-020
    def test_parts_are_joined_in_order(self):
        self.assertEqual(disqualified_name_key("Alex", "Quinn", "SAMPLE"),
                         "ALEX QUINN SAMPLE")
        self.assertEqual(disqualified_name_key("Alex", None, "O'Sample-Test"),
                         "ALEX OSAMPLE TEST")
        self.assertEqual(disqualified_name_key(None, None, "Sample"), "SAMPLE")

    # REQ-DISQ-020: equal to the officer's key for the same person
    def test_agrees_with_officer_key(self):
        self.assertEqual(disqualified_name_key("Alex", "Quinn", "Sample"),
                         officer_name_key("SAMPLE, Alex Quinn"))

    # REQ-DISQ-030
    def test_no_parts_is_null(self):
        self.assertIsNone(disqualified_name_key(None, None, None))
        self.assertIsNone(disqualified_name_key("-", None, "."))


if __name__ == "__main__":
    unittest.main()
