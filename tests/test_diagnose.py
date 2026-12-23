import csv
import tempfile
import unittest
from pathlib import Path

from links.companies.diagnose import first_bad_row

COLUMNS = ["CompanyName", "CompanyNumber", "IncorporationDate", "DissolutionDate"]
HEADER = b"CompanyName, CompanyNumber,IncorporationDate,DissolutionDate\n"
GOOD = b'"ZEBRAQUILL LTD","TS000001","01/02/2001",""\n'
SECRET = b"VERMILIONOTTER"


class FirstBadRowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "data.csv"

    def diagnose(self, body: bytes, eol: bytes = b"\n", header: bytes = HEADER):
        self.path.write_bytes((header + body).replace(b"\n", eol))
        return first_bad_row(self.path, COLUMNS)

    def assert_bad(self, body: bytes, line: int, cause: str):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol, cause=cause):
                result = self.diagnose(body, eol)
                # REQ-CH-028: line and cause. REQ-CH-029: nothing else, so no value.
                self.assertEqual(result, (line, cause))

    def test_every_cause(self):
        # REQ-CH-028 REQ-CH-029
        cases = {
            "too few fields": b"VERMILIONOTTER,TS000002,01/02/2001\n",
            "too many fields": b"VERMILIONOTTER,TS000002,,,VERMILIONOTTER\n",
            "unterminated quoted field": b'VERMILIONOTTER,TS000002,,"VERMIL',
            "malformed quoting": b'"VERMILION"OTTER,TS000002,,\n',
            "field too large": SECRET * 200_000 + b",TS000002,,\n",
            "invalid UTF-8": b"VERMILION\xff,TS000002,,\n",
            "invalid date in IncorporationDate": SECRET + b",TS000002,31/02/2001,\n",
            "invalid date in DissolutionDate": SECRET + b",TS000002,,2001-02-03\n",
        }
        for cause, row in cases.items():
            self.assert_bad(GOOD + row, 3, cause)

    def test_line_after_multi_line_fields_and_blank_lines(self):
        # REQ-CH-028: the line on which the row starts
        multi = b'"ZEBRA\nQUILL\n""LTD""",TS000001,,\n'
        self.assert_bad(multi + b"\n" + SECRET + b"\n", 6, "too few fields")

    def test_bad_multi_line_row_reports_its_starting_line(self):
        # REQ-CH-028
        row = b'"VERMILION\nOTTER",TS000002,99/99/2001,\n'
        self.assert_bad(GOOD + row + GOOD, 3, "invalid date in IncorporationDate")

    def test_cut_off_quote_followed_by_more_lines_keeps_the_line(self):
        # REQ-CH-028
        self.assert_bad(GOOD + b'"VERMIL,TS000002,,\n' + SECRET + b",TS000003,,\n",
                        3, "unterminated quoted field")

    def test_first_of_several_bad_rows(self):
        # REQ-CH-028
        self.assert_bad(SECRET + b"\n" + SECRET + b",a,b,c,d\n", 2, "too few fields")

    def test_row_with_no_company_number_still_has_its_date_checked(self):
        # REQ-CH-028
        self.assert_bad(b"X,,1/2/2001,\n", 2, "invalid date in IncorporationDate")

    def test_good_file(self):
        # REQ-CH-028: nothing bad, including what the load accepts
        limit = csv.field_size_limit()
        body = (GOOD + b"\n" + b"X,TS000002, 29/02/2000 ,\n"
                + b"y" * 200_000 + b",TS000003,,\n")
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                self.assertIsNone(self.diagnose(body, eol))
        self.assertEqual(csv.field_size_limit(), limit)

    def test_byte_order_mark_before_a_quoted_multi_line_header(self):
        # REQ-CH-028
        header = (b'\xef\xbb\xbf"CompanyName\n",CompanyNumber,'
                  b"IncorporationDate,DissolutionDate\n")
        self.assertEqual(self.diagnose(SECRET + b"\n", header=header),
                         (3, "too few fields"))


if __name__ == "__main__":
    unittest.main()
