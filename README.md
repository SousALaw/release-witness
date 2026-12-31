# Release Witness

A failed test disappeared from the next CI run. Did anyone fix it?

Release Witness compares two JUnit reports and produces a **rerun list** for confirmed failures and a **human review queue** for gaps in the evidence. Only an observed fail-to-pass transition is marked fixed. A missing test, a skip or conflicting retries can never prove a fix.

Built for [Future AGI Hacks](https://spaces.geekroom.co.in/hackathons/future-agi-hacks), problem 02 (engineering), track 01 (a real job). The agent and comparison logic were written on 31 December 2026. The optional example uses the separate public project Second Look as a test subject.

## Run without a key

Use Node.js 22.18+ and Python 3.11+ on your PATH. Set `PYTHON` to an interpreter path if needed. From this directory run

```sh
npm ci --ignore-scripts --no-audit --no-fund
node gate.mjs base.xml head.xml demo.sqlite3
node gate.mjs base.xml head.xml demo.sqlite3
node eval.mjs
python -B -m unittest -v
```

On systems where Python is called python3, use that for the last command. The first call should return BLOCK, two reruns, three cases for human review and six new records. On the next call all six records are reused. Change either report and only cases with different evidence need fresh records.

The default mode runs the **Omega** agent runtime with an offline decision policy. It sends no prompts to an LLM. Omega selects a comparison tool, then branches on the actual counts. Clean inputs skip both follow-ups. The agent can prepare evidence but cannot merge code, authorize a release or execute XML content.

To test a real supported model, configure the corresponding Omega provider locally and explicitly supply a fourth argument after the ledger path, e.g. `vendor:model`. This opt-in mode may incur provider costs and has not been validated here. Only use synthetic inputs with remote providers. The normal tool outputs contain counts. Free-form model output never overrides the deterministic decision. Missing required tool calls abort the run.

## What is verified

* Python records every case in a separate SQLite transaction. The ledger is local. Keys include suite, class, case name, and the ordered status observations on each side. A restart parses the inputs again and rechecks existing verdicts before reuse. A changed verdict is repaired. This protects against accidental stale data, not an adversary controlling the host.
* `test_live.py` forcibly kills the comparison worker after 400 committed records in a generated 800-case run, then resumes through Omega. It checks the list of 89 regressions against an independent oracle and compares the rows with a clean run. The outer agent starts again. No claim is made about restoring a remote model session.
* `eval.mjs` invokes Omega's local `evaluateDataset` on nine labelled input pairs, checking the decision and both queue lengths. It exits nonzero on any wrong score or failed example. These are local checks, not official leaderboard points.
* Inputs are small trusted UTF-8 reports with standard JUnit test cases. Suite names are significant. Renames and missing tests require review. The agent cannot tell why a test failed. NO_FAILURE_OBSERVED never grants release approval. Do not pass secrets, private logs, or arbitrary untrusted archives.

## Real repository exercise

With uv installed, clone [Second Look at 3054547](https://github.com/SousALaw/second-look/tree/3054547cf6759967de3a042b83baa0701951c6e2) alongside this project. Inspect that checkout before executing its tests.

```sh
uv run --isolated --with pytest==9.2.0 python demo_repo.py ../second-look
```

This copies only two Python files into a temporary directory. It runs the real test suite twice and deliberately injects a boundary error into the copy for the second run. Eight tests pass at baseline. The changed version has one failure. The final decision must be BLOCK with only `test_incomplete_data` on the rerun list. The original checkout is untouched.
