"""Reproducible offline drill with fresh JUnit inputs and a real worker kill."""
import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory


def generate(root, seed):
    tokens = random.Random(seed).sample(range(1_000_000), 127)
    names = [f"case{token}" for token in tokens]
    failures = set(names[seed % 7::7])
    skips = set(names[seed % 11::11])
    paths = []
    for version in ("before", "after"):
        doc = ['<testsuites xmlns="urn:example">']
        for target in ("linux", "arm", "win"):
            doc.append(f'<testsuite name="{target}"><testsuite name="shared">')
            for name in names:
                tag = ""
                if version == "after":
                    if target == "arm" and name in failures:
                        tag = "<failure/>"
                    if target == "win" and name in skips:
                        tag = "<skipped/>"
                doc.append(f'<testcase classname="unit" name="{name}">{tag}</testcase>')
            doc.append("</testsuite></testsuite>")
        path = root / (version + ".xml")
        path.write_text("".join(doc) + "</testsuites>", encoding="utf8")
        paths.append(path)
    return paths, failures, skips


def main(seed, at):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        files, failures, skips = generate(root, seed)
        db = root / "records.sqlite3"
        print(f"Seed {seed}   |   3 modules x 127 same-name tests")
        print(f"Expected: {len(failures)} ARM failures, {len(skips)} Windows skips")
        worker = [sys.executable, "triage.py", *files, "--ledger", db, "--checkpoint"]
        with subprocess.Popen(worker, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
            try:
                for message in proc.stderr:
                    if message.strip() == f"committed {at}".encode():
                        proc.kill()
                        print(f"Worker killed after checkpoint {at}")
                        break
                else:
                    raise RuntimeError("Checkpoint was never reached")
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)

        def run(ledger):
            payload = subprocess.check_output(
                ["node", "gate.mjs", *files, ledger], timeout=90,
                env={**os.environ, "PYTHON": sys.executable})
            return json.loads(payload)

        print("Restarting through Omega (local policy, no hosted model)...")
        result = run(db)
        print(f"Reused {result['reused']}   |   New {result['new']}   |   Total {result['checked']}")
        assert at <= result["reused"] < 381
        assert result["checked"] == result["new"] + result["reused"] == 381
        assert result["decision"] == "BLOCK"
        for key, target, names in (("rerun", "arm", failures), ("humanReview", "win", skips)):
            rows = result[key]
            assert len(rows) == len(names)
            assert {(tuple(r["suitePath"]), r["name"]) for r in rows} == {
                ((target, "shared"), name) for name in names}
            print(f"{target}/shared   |   {key}: {len(rows)}   |   Exact match")
        kinds = result["omegaEvents"]
        assert kinds[0] == "run.started" and kinds[-1] == "run.finished"
        assert kinds.count("tool.finished") == kinds.count("tool.started") == 3
        print(f"Omega: {len(kinds)} events, {kinds.count('tool.finished')} completed tools")
        print(" -> ".join(step["name"] for step in result["trace"]))
        clean = run(root / "clean.sqlite3")
        for field in ("decision", "checked", "rerun", "humanReview"):
            assert result[field] == clean[field]
        print("BLOCK   |   Queues match a clean run. No automatic approval.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--at", type=int, choices=range(1, 360), metavar="1..359", default=160)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O to enable validation")
    main(args.seed, args.at)
