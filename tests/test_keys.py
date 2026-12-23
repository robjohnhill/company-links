import unittest

import duckdb

from links.companies.keys import name_key_sql, postcode_key_sql


class KeyTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = duckdb.connect()

    @classmethod
    def tearDownClass(cls):
        cls.con.close()

    def check(self, key_sql, cases):
        """Run the SQL over a table column, as the load does."""
        self.con.execute("CREATE OR REPLACE TABLE t (i INTEGER, v VARCHAR)")
        self.con.executemany("INSERT INTO t VALUES (?, ?)", list(enumerate(cases)))
        rows = self.con.execute(
            f"SELECT v, {key_sql('v')} FROM t ORDER BY i").fetchall()
        self.assertEqual(len(rows), len(cases))
        for value, got in rows:
            with self.subTest(value=value):
                self.assertEqual(got, cases[value])


class NameKeyTests(KeyTestCase):
    # REQ-CH-018
    def test_cleaning(self):
        self.check(name_key_sql, {
            "The Invented Widget Company Limited": "INVENTED WIDGET COMPANY LTD",
            "INVENTED  WIDGETS (THEALE) LTD.": "INVENTED WIDGETS THEALE LTD",
            "Invented & Sons Limited": "INVENTED AND SONS LTD",
            "Invented&Sons Limited": "INVENTED AND SONS LTD",
            "SMITH-JONES INVENTED LIMITED": "SMITH JONES INVENTED LTD",
            "Smith/Jones Invented Ltd": "SMITH JONES INVENTED LTD",
            "Smith\u2013Jones\u2014Invented": "SMITH JONES INVENTED",
            "  Invented\t\u00a0Trading  the ": "INVENTED TRADING",
            "Invented The Widgets": "INVENTED WIDGETS",
            "Invented 24's \u00a3!": "INVENTED 24S",
            "": "",
        })

    # REQ-CH-018
    def test_welsh_letters_survive(self):
        self.check(name_key_sql, {
            "T\u0175r \u0177d Cyf": "T\u0174R \u0176D LTD",
            "Th\u00ea Dychmygol": "TH\u00ca DYCHMYGOL",
            "The\u0175 Invented": "THE\u0174 INVENTED",
            # A combining circumflex, not a precomposed letter.
            "Tw\u0302r Invented": "TW\u0302R INVENTED",
        })

    # REQ-CH-019
    def test_every_suffix(self):
        table = {
            "LTD": ["Limited", "Ltd", "Cyfyngedig", "Cyf."],
            "PLC": ["Public Limited Company", "P.L.C.",
                    "Cwmni Cyfyngedig Cyhoeddus", "CCC"],
            "LLP": ["Limited Liability Partnership", "LLP",
                    "Partneriaeth Atebolrwydd Cyfyngedig", "PAC"],
            "CIC": ["Community Interest Company", "CIC"],
            "LP": ["Limited Partnership", "LP"],
        }
        cases = {}
        for short, suffixes in table.items():
            for suffix in suffixes:
                cases[f"Invented Widgets {suffix}"] = f"INVENTED WIDGETS {short}"
                cases[suffix] = short
        self.check(name_key_sql, cases)

    # REQ-CH-019
    def test_suffix_only_at_end_and_as_whole_words(self):
        self.check(name_key_sql, {
            "Limited Edition Invented": "LIMITED EDITION INVENTED",
            "Cyf Invented Trading": "CYF INVENTED TRADING",
            "Invented Unlimited": "INVENTED UNLIMITED",
            "Invented Alp": "INVENTED ALP",
            "Invented Limited Ltd": "INVENTED LIMITED LTD",
        })


class PostcodeKeyTests(KeyTestCase):
    # REQ-CH-020
    def test_six_forms(self):
        cases = {}
        for key in ("Z9 9ZZ", "Z99 9ZZ", "Z9Z 9ZZ",
                    "ZZ9 9ZZ", "ZZ99 9ZZ", "ZZ9Z 9ZZ"):
            compact = key.replace(" ", "")
            cases[key] = key
            cases[compact.lower()] = key
            cases[f" {compact[:2]}  {compact[2:]} "] = key
        self.check(postcode_key_sql, cases)

    # REQ-CH-023
    def test_not_a_postcode(self):
        self.check(postcode_key_sql, dict.fromkeys(
            ["", "99999", "ZZ1", "INVENTEDLAND", "ZZZ1 1ZZ", "ZZ1 1Z",
             "ZZ1-1ZZ", "ZZ1 1ZZ X", None]))


if __name__ == "__main__":
    unittest.main()
