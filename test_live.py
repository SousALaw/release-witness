import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from triage import compare


class LiveTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "run.sqlite3"

    def write(self, name, data):
        path = self.root / name
        path.write_text(data, encoding="utf8")
        return path

    def run_gate(self, a, b):
        raw = subprocess.check_output(["node", "gate.mjs", a, b, self.db],
                                      env={**os.environ, "PYTHON": sys.executable}, timeout=45)
        return json.loads(raw)

    def test_hard_kill(self):
        for at in (37, 400, 619):
            with self.subTest(at=at):
                self.db = self.root / f"restart-{at}.sqlite3"
                self.check_restart(at)

    def check_restart(self, at):
        # The number of commits before death is deliberately not fixed.
        names = random.Random(121).sample(range(1000000), 800)
        def suite(fail):
            cases = "".join(f'<testcase name="id{n}">{fail if i % 9 == 0 else ""}</testcase>'
                            for i, n in enumerate(names))
            return "<testsuite>" + cases + "</testsuite>"
        a = self.write("a.xml", suite(""))
        b = self.write("b.xml", suite("<failure/>"))
        with subprocess.Popen([sys.executable, "triage.py", a, b, "--ledger", self.db,
                               "--checkpoint"], stderr=subprocess.PIPE, stdout=subprocess.DEVNULL) as proc:
            try:
                while True:
                    msg = proc.stderr.readline()
                    self.assertTrue(msg, "worker exited before test interruption")
                    if msg.strip() == f"committed {at}".encode():
                        proc.kill()
                        break
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
        report = self.run_gate(a, b)
        self.assertTrue(at <= report["reused"] < len(names))
        self.assertEqual(report["checked"], len(names))
        self.assertEqual(report["reused"] + report["new"], len(names))
        self.assertEqual(len(report["rerun"]), len(names[::9]))
        self.assertEqual(report["humanReview"], [])
        self.assert_trace(report)
        self.assertEqual(report["decision"], "BLOCK")
        self.assertEqual({r["name"] for r in report["rerun"]}, {f"id{x}" for x in names[::9]})
        self.assertEqual(compare(a, b, self.db)["cases"], compare(a, b, ":memory:")["cases"])
        self.assertEqual(compare(a, b, self.db)["new"], 0)
        print(f'Killed after {report["reused"]}, resumed {report["new"]}, '
              f'found {len(report["rerun"])} expected regressions')

    def assert_trace(self, result):
        events = result["omegaEvents"]
        self.assertEqual(events[0], "run.started")
        self.assertEqual(events[-1], "run.finished")
        self.assertEqual(events.count("tool.started"), len(result["trace"]))
        self.assertEqual(events.count("tool.finished"), len(result["trace"]))

    def test_google_test_outcomes(self):
        def report(attrs, body=""):
            return ('<testsuite name="math"><testcase name="DISABLED_sum" '
                    f'{attrs}>{body}</testcase></testsuite>')

        ran = 'status="run" result="completed"'
        disabled = 'status="notrun" result="suppressed"'
        a = self.write("before.xml", report(ran, "<failure/>"))
        for attrs, body, expected in [
            (ran, "", "fixed"),
            (disabled, "", "skipped"),
            ('status="notrun"', "", "skipped"),
            ('result="suppressed"', "", "skipped"),
            ('status="run" result="skipped"', "", "skipped"),
            (disabled, "<failure/>", "mixed"),
        ]:
            with self.subTest(attrs=attrs, body=body):
                b = self.write("after.xml", report(attrs, body))
                warm = compare(a, b, self.db)["cases"]
                self.assertEqual(warm, compare(a, b, ":memory:")["cases"])
                self.assertEqual(warm[0]["verdict"], expected)

    def test_bad_cache_never_releases(self):
        compare("base.xml", "head.xml", self.db)
        db = sqlite3.connect(self.db)
        with db:
            db.execute("UPDATE results SET verdict='fixed'")
        db.close()
        result = self.run_gate("base.xml", "head.xml")
        self.assertEqual((result["decision"], len(result["rerun"]), len(result["humanReview"])),
                         ("BLOCK", 2, 3))

    def test_same_leaf_in_two_packages(self):
        def report(status):
            return ('<testsuites><testsuite name="api"><testsuite name="unit">'
                    '<testcase classname="Check" name="run"/></testsuite></testsuite>'
                    '<testsuite name="cli"><testsuite name="unit">'
                    f'<testcase classname="Check" name="run">{status}</testcase>'
                    '</testsuite></testsuite></testsuites>')
        a = self.write("before.xml", report(""))
        b = self.write("after.xml", report("<error/>"))
        gate = self.run_gate(a, b)
        self.assertEqual(gate["decision"], "BLOCK")
        self.assertEqual(gate["checked"], 2)
        self.assert_trace(gate)
        self.assertEqual([x["suitePath"] for x in gate["rerun"]], [["cli", "unit"]])
        self.assertEqual(gate["humanReview"], [])

    def test_namespaces_and_modules(self):
        xml = ('<testsuites xmlns="urn:ci"><testsuite name="one"><testcase name="same">'
               '{}</testcase></testsuite><testsuite name="two"><testcase name="same"/>'
               '</testsuite></testsuites>')
        a = self.write("a.xml", xml.format(""))
        b = self.write("b.xml", xml.format("<failure/>"))
        self.assertEqual([r["verdict"] for r in compare(a, b, self.db)["cases"]],
                         ["regression", "stable"])

    def test_rename_and_retry_are_not_fixes(self):
        a = self.write("before.xml", '<testsuite><testcase name="old"><error/></testcase></testsuite>')
        b = self.write("after.xml", '<testsuite><testcase name="new"><flakyFailure/>'
                       '</testcase></testsuite>')
        result = self.run_gate(a, b)
        self.assertEqual(result["decision"], "REVIEW")
        self.assertCountEqual([r["verdict"] for r in result["humanReview"]], ["missing", "mixed"])
        self.assertEqual(len(result["trace"]), 2)
        self.assert_trace(result)

    def test_no_failure_does_not_approve(self):
        a = self.write("ok.xml", '<testsuite><testcase name="ok"/></testsuite>')
        result = self.run_gate(a, a)
        self.assertEqual(result["decision"], "NO_FAILURE_OBSERVED")
        self.assertEqual(len(result["trace"]), 1)
        self.assert_trace(result)

    def test_incomplete_xml_never_releases(self):
        for xml in ("<testsuite/>", "<testsuite><testcase/></testsuite>",
                    "<!DOCTYPE testsuite><testsuite/>", "<report/>"):
            with self.assertRaises(ValueError):
                compare("base.xml", self.write("bad.xml", xml), self.db)
