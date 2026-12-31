import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from triage import compare, classify


class TestTriage(unittest.TestCase):
    def test_recovery(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tmp.sqlite3"
            args = ("base.xml", "head.xml", path)
            with self.assertRaises(InterruptedError):
                compare(*args, stop_after=2)
            result = compare(*args)
            self.assertEqual((result["new"], result["reused"]), (4, 2))
            self.assertEqual([r["verdict"] for r in result["cases"]],
                             ["regression", "fixed", "missing", "skipped", "mixed", "still-failing"])
            self.assertEqual(result["cases"], compare(*args)["cases"])
            self.assertEqual(result["cases"], compare(*args[:2], ":memory:")["cases"])
            self.assertEqual(compare(*args)["new"], 0)
            self.assertEqual(compare("base.xml", "base.xml", path)["reused"], 1)

    def test_no_prior_execution(self):
        self.assertEqual(classify([], ["fail"]), "unbaselined-fail")
        self.assertEqual(classify(["skip"], ["pass"]), "unbaselined-pass")

    def test_retries(self):
        self.assertEqual(classify(["fail", "pass"], ["pass"]), "mixed")
        self.assertEqual(classify(["pass"], ["pass", "pass"]), "stable")
