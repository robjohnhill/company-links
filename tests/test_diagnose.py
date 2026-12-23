import csv
import io
import unittest

from links.companies.diagnose import check_rows

COLUMNS = ["CompanyName", "CompanyNumber", "IncorporationDate", "DissolutionDate"]
HEADER = b"CompanyName, CompanyNumber,IncorporationDate,DissolutionDate\n"
GOOD = b'"ZEBRAQUILL LTD","TS000001","01/02/2001",""\n'
SECRET = b"VERMILIONOTTER"


def run(data: bytes, out=None):
    """check_rows over `data`, read as `prepare_csv` reads a file."""
    lines = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig",
                             errors="surrogateescape", newline="")
    headers = []
    check = check_rows(lines, on_header=headers.append, out=out)
    assert headers in ([], [check.columns]), headers
    return check


class CheckRowsTest(unittest.TestCase):
    def diagnose(self, body: bytes, eol: bytes = b"\n", header: bytes = HEADER):
        return run((header + body).replace(b"\n", eol)).bad_row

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

    # REQ-CH-030
    def test_split_record_is_joined_and_written_without_the_break(self):
        for eol in (b"\n", b"\r\n"):
            for first, second in ((b"A,TS000002", b",01/02/2001,"),
                                  (b'"A\nB",TS000002,01/02/2001', b',""'),
                                  (b"A", b",TS000002,,")):
                with self.subTest(eol=eol, first=first):
                    data = HEADER + first + b"\n" + second + b"\n" + GOOD
                    out = io.StringIO(newline="")
                    check = run(data.replace(b"\n", eol), out)
                    self.assertEqual((check.bad_row, check.repaired), (None, 1))
                    self.assertEqual(check.columns, COLUMNS)
                    self.assertEqual(
                        out.getvalue().encode(),
                        (HEADER + first + second + b"\n" + GOOD).replace(b"\n", eol))

    # REQ-CH-030 REQ-CH-031: half a record, empty lines, the other half
    def test_empty_lines_between_the_halves(self):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                data = (HEADER + b"A,TS000002\n\n\n,,\n\n").replace(b"\n", eol)
                out = io.StringIO(newline="")
                check = run(data, out)
                self.assertEqual((check.bad_row, check.repaired), (None, 1))
                self.assertEqual(out.getvalue().encode(),
                                 (HEADER + b"A,TS000002,,\n\n").replace(b"\n", eol))

    # REQ-CH-030
    def test_splits_that_are_not_repaired(self):
        for body in (b"A\n,TS000002\n,,\n",  # three lines
                     b"A,TS000002\n,\n",  # join too short
                     b"A,TS000002\n,,,\n",  # join too long
                     b"A,TS000002\nX,,\n",  # no leading comma
                     b"A,TS000002\n" + GOOD,
                     b'A,TS000002\n,"x"y,\n',  # CSV error on the next line
                     b"A,TS000002"):  # end of file
            self.assert_bad(GOOD + body, 3, "too few fields")

    # REQ-CH-028 REQ-CH-030
    def test_joined_row_gets_every_check_at_its_first_line(self):
        self.assert_bad(GOOD + b"A,TS000002\n,31/02/2001,\n", 3,
                        "invalid date in IncorporationDate")
        self.assert_bad(GOOD + b"A,TS000002\n,,\xff\n", 3, "invalid UTF-8")

    # REQ-CH-030: a complete row with an empty name is not a continuation
    def test_complete_row_starting_with_a_comma(self):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                data = HEADER + GOOD + b",TS000002,,\n\n,TS000003,,\n"
                check = run(data.replace(b"\n", eol))
                self.assertEqual((check.bad_row, check.repaired), (None, 0))

    # REQ-CH-017
    def test_empty_surplus_field_and_space_after_a_quote(self):
        self.assert_bad(b"A,TS000002,,,\n", 2, "too many fields")
        self.assert_bad(b'"B" ,TS000002,,\n', 2, "malformed quoting")

    # REQ-CH-028 REQ-CH-031
    def test_empty_lines_before_the_header(self):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                check = run((b"\n\n" + HEADER + b"SECRET\n").replace(b"\n", eol))
                self.assertEqual((check.header_line, check.columns, check.bad_row),
                                 (3, COLUMNS, (4, "too few fields")))

    # REQ-CH-017 REQ-CH-029
    def test_bad_header(self):
        for header, cause in ((b"\xff,x\n", "invalid UTF-8"),
                              (b'"CompanyName', "unterminated quoted field"),
                              (b'"Company"Name,x\n', "malformed quoting"),
                              (b"x" * 3_000_000, "field too large")):
            with self.subTest(cause):
                check = run(b"\n" + header)
                self.assertEqual((check.bad_row, check.columns), ((2, cause), []))

    def test_file_with_no_rows_has_an_empty_header(self):
        headers = []
        check_rows(["\n"], on_header=headers.append)
        self.assertEqual(headers, [[]])


if __name__ == "__main__":
    unittest.main()
