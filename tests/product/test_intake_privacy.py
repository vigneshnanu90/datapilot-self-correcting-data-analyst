"""Uploads are checked strictly, and personal data stays on the server."""
import unittest

from support import CSV, QUESTION, SPEC, facts_for

from app.ai import prompts, verification
from app.ai.contracts import AnalysisSpec
from app.services import intake, privacy


def rows(header, *lines):
    return "\n".join([header, *lines]).encode()


class Intake(unittest.TestCase):
    def reject(self, data, pattern):
        with self.assertRaisesRegex(intake.InvalidCsv, pattern) as error:
            intake.describe(data)
        return str(error.exception)

    def types(self, data):
        return {c["name"]: c["type"] for c in intake.describe(data)["columns"]}

    def test_other_names_and_delimiters(self):
        for d in ",;\t|":
            data = rows(d.join(("Sold on", "Zone", "Qty", "Rate")), *(d.join((f"{n}.09.2026", "A", "2", "3.5")) for n in range(10, 20)))
            self.assertEqual(self.types(b"\xef\xbb\xbf" + data), {"Sold on": "date", "Zone": "text", "Qty": "number", "Rate": "number"})

    def test_broken_files(self):
        self.reject(b"", "empty")
        self.reject(b"PK\x03\x04\0\0", "not a text CSV")
        self.reject("región,ventas\nA,1".encode("latin-1"), "UTF-8")
        self.reject(b"a,b\n", "header row")
        self.reject(b"a\n1\n", "Only one column")
        self.reject(b"a,A\n1,2\n", "same header")
        self.reject(b"a,\n1,2\n", "needs a header")
        self.reject(b"a,b\n1,2\n1,2,3\n", "Line 3 has 3 fields")
        self.reject(b'a,b\n1,"2\n', "structure is broken")
        self.reject(b"a,b\nx,y\n", "No usable number")
        self.reject(b"x" * (intake.MAX_BYTES + 1), "10 MB")
        self.reject(b"a,b\n" + b"1,2\n" * (intake.MAX_ROWS + 1), "200,000")

    def test_unclear_values(self):
        self.reject(rows("day,sales", "01/02/2026,5", "03/04/2026,6"), "day/month or month/day")
        self.assertEqual(self.types(rows("day,sales", "01/02/2026,5", "23/04/2026,6"))["day"], "date")
        self.reject(rows("discount,sales", "10,5", "5,6"), "fractions from 0 to 1")
        self.reject(rows("price,sales", "$5,5", "₹5,6"), "mixes currencies")
        self.reject(rows("day,sales", *["2026-01-01,5"] * 9, "2026-01-02,oops"), "line 11")
        self.reject(rows("day,sales", *["2026-01-01,5"] * 6, *["02.01.2026,5"] * 6), "mixes date formats")

    def test_messages_hold_no_cell_values(self):
        text = self.reject(rows("customer_phone,sales", *["12345,5"] * 9, "Asha Rao,5"), "One column")
        self.assertNotIn("Asha", text)
        self.assertNotIn("customer", text)

    def test_numbers(self):
        for raw, value in (("₹1,23,456.50", "123456.50"), ("-5", "-5"), ("$ 1,234", "1234"), ("12.5%", "0.125"), (".5", "0.5")):
            self.assertEqual(str(intake.number(raw)), value)
        for raw in ("1,2", "12a", "1e5", "--5", "=1+1", "(5)"):
            self.assertIsNone(intake.number(raw))


class Privacy(unittest.TestCase):
    def test_sensitive_columns(self):
        for name in ("customer", "Customer Name", "customerEmail", "phone_no", "Order ID", "order_id", "AccountNumber", "salesperson", "Address", "invoice", "PAN", "age"):
            self.assertTrue(privacy.person_header(name), name)
        for name in ("category", "Region", "product_name", "unit_price", "units", "discount", "order_date", "revenue", "Sales Channel", "Payment Mode"):
            self.assertFalse(privacy.person_header(name), name)

    def test_sensitive_content(self):
        found = {c["name"]: c["sensitive"] for c in intake.describe(rows("region,extra,label,sales", *(f"r{n}@example.com,+91 98765 4321{n},name {n},5" for n in range(8))))["columns"]}
        self.assertEqual(found, {"region": True, "extra": True, "label": True, "sales": False})

    def test_model_never_sees_withheld_names_or_values(self):
        text = prompts.describe(intake.describe(CSV), "Ask asha@example.com or +91 98765 43210 about category")
        for word in ("customer", "Test Person", "asha", "98765", "South", "Earbuds"):
            self.assertNotIn(word, text)
        self.assertIn("1 more columns are withheld", text)

    def test_small_groups_of_unknown_columns_are_withheld(self):
        data = rows("day,tier,sales", *["2026-09-01,gold,5"] * 6, *["2026-09-01,vip,5"] * 4)
        self.assertTrue(intake.describe(data)["columns"][1]["sensitive"])
        self.assertFalse(intake.describe(data + b"\n2026-09-01,vip,5")["columns"][1]["sensitive"])

    def test_aggregates_and_findings_cannot_use_withheld_columns(self):
        spec = AnalysisSpec.model_validate({**SPEC, "dimension": "customer_name"})
        errors = " ".join(verification.spec_errors(spec, intake.describe(CSV)))
        self.assertTrue(errors)
        self.assertNotIn("customer", errors)
        facts, profile = facts_for()
        message = prompts.review_request(QUESTION, facts.spec, facts, "answer", [])
        self.assertNotIn("Test Person", message)

    def test_diagnostics_hide_values(self):
        source = "frame['revenue'].sum()\nfloat(x)"
        cases = {"Traceback\n  File \"/in/analysis.py\", line 7, in <module>\nKeyError: 'revenue'": "KeyError in line 7: 'revenue'",
                 "ValueError: could not convert string to float: 'Asha Rao asha@example.com 9876543210'": None,
                 "AshaRaoError: secret": None, "KeyError: 'Müller'": None}
        for stderr, want in cases.items():
            text = privacy.diagnose(stderr, source, ["units"])
            if want:
                self.assertEqual(text, want)
            for word in ("Asha", "Rao", "example", "98765", "secret", "ller"):
                self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
