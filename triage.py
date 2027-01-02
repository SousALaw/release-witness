"""Compare two JUnit reports without treating missing or skipped tests as fixes."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def cases(path):
    raw = Path(path).read_bytes()
    if len(raw) > 16_000_000 or b"<!DOCTYPE" in raw.upper() or b"\0" in raw:
        raise ValueError("Use UTF-8 JUnit XML without a DTD, up to 16 MB")
    root = ET.fromstring(raw.decode("utf-8-sig"))
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("Missing JUnit root")
    results = {}
    parents = {child: parent for parent in root.iter() for child in parent}
    for suite in root.iter("testsuite"):
        path_parts = []
        cursor = suite
        while cursor is not None:
            if cursor.tag == "testsuite":
                path_parts.append(cursor.get("name", ""))
            cursor = parents.get(cursor)
        suite_path = tuple(reversed(path_parts))
        for case in suite.findall("testcase"):
            name = case.get("name", "").strip()
            if not name:
                raise ValueError("Unnamed case")
            key = (suite_path, case.get("classname", ""), name)
            statuses = results.setdefault(key, [])
            tags = {child.tag for child in case}
            fail = bool(tags & {"failure", "error"})
            if tags & {"flakyFailure", "flakyError", "rerunFailure", "rerunError"}:
                statuses.append("fail")
            if fail:
                statuses.append("fail")
            # GoogleTest can suppress a case without a <skipped> child.
            if ("skipped" in tags or case.get("status") == "notrun"
                    or case.get("result") in {"suppressed", "skipped"}):
                statuses.append("skip")
            elif not fail:
                statuses.append("pass")
    if not results:
        raise ValueError("Empty report. Check the test runner before comparing.")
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


def compare(base, head, ledger, stop_after=None, checkpoint=False):
    left, right = cases(base), cases(head)
    db = sqlite3.connect(ledger)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS results(evidence TEXT PRIMARY KEY, verdict TEXT)")
        added, rows = 0, []
        for key in sorted(left.keys() | right.keys()):
            suite_path, classname, name = key
            suite = suite_path[-1]
            a, b = left.get(key, []), right.get(key, [])
            # Keep flat v2 checkpoints readable. Nested paths must never alias a flat key.
            identity = [2, suite] if len(suite_path) == 1 else [3, suite_path]
            evidence = json.dumps([*identity, classname, name, a, b], ensure_ascii=False)
            found = db.execute("SELECT verdict FROM results WHERE evidence=?", (evidence,)).fetchone()
            if found and found[0] == classify(a, b):
                verdict = found[0]
            else:
                verdict = classify(a, b)
                with db:
                    db.execute("INSERT OR REPLACE INTO results VALUES (?,?)", (evidence, verdict))
                added += 1
                if checkpoint:
                    print(f"committed {added}", file=sys.stderr, flush=True)
                if added == stop_after:
                    raise InterruptedError("Checkpoint saved. Run again without --stop-after.")
            rows.append(dict(suite=suite, suitePath=list(suite_path), classname=classname, name=name, base=a, head=b, verdict=verdict))
        return dict(new=added, reused=len(rows)-added, cases=rows)
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("head", type=Path)
    parser.add_argument("--ledger", default="progress.sqlite3")
    parser.add_argument("--stop-after", type=int)
    parser.add_argument("--checkpoint", action="store_true")
    try:
        print(json.dumps(compare(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
    except InterruptedError as exc:
        parser.exit(75, str(exc) + "\n")
