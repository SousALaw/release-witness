"""Run pytest against two temporary copies of a trusted Second Look checkout."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

src = Path(sys.argv[1]).resolve()
with TemporaryDirectory() as folder:
    root = Path(folder)
    for name in ("second_look.py", "test_second_look.py"):
        (root / name).write_bytes((src / name).read_bytes())
    code = root / "second_look.py"
    original = code.read_text("utf8")
    guard = 'len(commit["files"]) >= 300'
    if original.count(guard) != 1:
        sys.exit("Expected Second Look at 3054547")
    for label in ("base", "mutant"):
        if label == "mutant":
            # Deliberate one-character boundary regression, only in the sandbox.
            code.write_text(original.replace(guard, guard.replace(">=", ">")), encoding="utf8")
        proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "--tb=no",
                               f"--junitxml={label}.xml"], cwd=root)
        if proc.returncode != int(label == "mutant"):
            sys.exit("Unexpected pytest result")
    report = json.loads(subprocess.check_output([
        "node", "gate.mjs", root / "base.xml", root / "mutant.xml", root / "demo.sqlite3"
    ], timeout=45))
    print(json.dumps(report, indent=2))
    if report["decision"] != "BLOCK" or [r["name"] for r in report["rerun"]] != ["test_incomplete_data"]:
        sys.exit("Expected one detected regression")
