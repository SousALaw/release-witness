"""Compare two JUnit reports without treating missing or skipped tests as fixes."""
import argparse
import json
import sqlite3
from pathlib import Path
from xml.etree import ElementTree as ET


def cases(path):
    results = {}
    for case in ET.parse(path).iter("testcase"):
        key = (case.get("classname", ""), case.attrib["name"])
        failed = any(case.find(tag) is not None for tag in ("failure", "error"))
        status = "fail" if failed else "skip" if case.find("skipped") is not None else "pass"
        results.setdefault(key, []).append(status)
    return results


def classify(before, after):
    if not after:
        return "missing"
    if len(set(after)) > 1 or len(set(before)) > 1:
        return "mixed"
    if after[0] == "skip":
        return "skipped"
    if not before or before[0] == "skip":
        return "unbaselined-" + after[0]
    if before[0] == after[0]:
        return "still-failing" if after[0] == "fail" else "stable"
    return "regression" if after[0] == "fail" else "fixed"


def compare(base, head, ledger, stop_after=None):
    left, right = cases(base), cases(head)
    db = sqlite3.connect(ledger)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS results(evidence TEXT PRIMARY KEY, verdict TEXT)")
        added, rows = 0, []
        for suite, name in sorted(left.keys() | right.keys()):
            key = (suite, name)
            a, b = left.get(key, []), right.get(key, [])
            evidence = json.dumps([1, suite, name, a, b], ensure_ascii=False)
            found = db.execute("SELECT verdict FROM results WHERE evidence=?", (evidence,)).fetchone()
            if found:
                verdict = found[0]
            else:
                verdict = classify(a, b)
                with db:
                    db.execute("INSERT INTO results VALUES (?,?)", (evidence, verdict))
                added += 1
                if added == stop_after:
                    raise InterruptedError("Checkpoint saved. Run again without --stop-after.")
            rows.append(dict(suite=suite, name=name, base=a, head=b, verdict=verdict))
        return dict(new=added, reused=len(rows)-added, cases=rows)
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("head", type=Path)
    parser.add_argument("--ledger", default="progress.sqlite3")
    parser.add_argument("--stop-after", type=int)
    try:
        print(json.dumps(compare(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
    except InterruptedError as exc:
        parser.exit(75, str(exc) + "\n")
