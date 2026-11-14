"""Score saved implementation runs check by check, without calling any model.

    .venv/bin/python -I docs/open-weight/screen/rescore.py            # latest completed run per model and test
    .venv/bin/python -I docs/open-weight/screen/rescore.py --tests I3-093-policy-captures

For each run it rebuilds the grading copy (the model's workspace with the current hidden
tests laid over it), runs every hidden test file, and records each check as pass or fail.
Checks listed under `dropped_checks` in catalog.yaml are left out of the score. Writes
checks.json in each run folder and check-scores.csv here.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_screen as rs  # noqa: E402

IMPL = [t["id"] for t in rs.CATALOG["tests"] if t["job"] == "implement"]
OUT = HERE / "check-scores.csv"


# Runs one test module and prints {test name: passed} as the last line of stdout. Parsing
# unittest's text output misses checks whose code writes to stderr mid-line.
RUNNER = """
import json, sys, unittest
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
class Result(unittest.TestResult):
    def __init__(self):
        super().__init__(); self.seen = {}
    def addSuccess(self, test): self.seen[test._testMethodName] = True
    def addFailure(self, test, err): self.seen[test._testMethodName] = False
    def addError(self, test, err):
        ok_case = isinstance(test, unittest.TestCase) and type(test).__name__ != '_FailedTest'
        self.seen[test._testMethodName if ok_case else 'LOAD_ERROR'] = False
    def addSkip(self, test, reason): self.seen[test._testMethodName] = False
result = Result()
suite.run(result)
print(json.dumps(result.seen))
"""


def python_checks(tree: Path, test_file: str) -> dict[str, bool]:
    module = test_file[:-3].replace("/", ".")
    proc = subprocess.run(
        [str(rs.ENGINE_BIN / "python"), "-c", RUNNER, module],
        cwd=tree, capture_output=True, text=True, check=False, timeout=900,
    )  # fmt: skip
    try:
        seen = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        seen = {}
    short = module.rsplit(".", 1)[-1]
    found = {f"{short}:{name}": ok for name, ok in seen.items()}
    if not found or "LOAD_ERROR" in seen:
        found[f"{short}:import"] = False  # the file could not load or set up: nothing ran
    return found


def vitest_checks(tree: Path, files: list[str]) -> dict[str, bool]:
    vitest = tree / "node_modules" / ".bin" / "vitest"
    report = tree / "vitest-report.json"
    found: dict[str, bool] = {}
    groups = [
        ([f for f in files if not f.startswith("functions/")], []),
        ([f[len("functions/"):] for f in files if f.startswith("functions/")], ["--root", "functions"]),
    ]  # fmt: skip
    for names, extra in groups:
        if not names:
            continue
        report.unlink(missing_ok=True)
        subprocess.run(
            [str(vitest), "run", *extra, *names, "--reporter=json", f"--outputFile={report}"],
            cwd=tree, capture_output=True, text=True, check=False, timeout=900,
        )  # fmt: skip
        if not report.exists():
            for name in names:
                found[f"{name}:run"] = False
            continue
        data = json.loads(report.read_text(encoding="utf-8"))
        for suite in data.get("testResults", []):
            short = Path(suite["name"]).name
            if not suite.get("assertionResults"):
                found[f"{short}:load"] = False
            for case in suite.get("assertionResults", []):
                found[f"{short}:{case['fullName']}"] = case["status"] == "passed"
    return found


def score(test_id: str, run_dir: Path) -> dict[str, bool]:
    test = rs.catalog_entry(test_id)
    key = json.loads((rs.KEYS / f"{test_id}.json").read_text(encoding="utf-8"))
    rs.overlay_and_test(test, key, run_dir)  # rebuilds run_dir/grading with current oracles
    tree = run_dir / "grading"
    files = key["oracle"]["files"]
    checks: dict[str, bool] = {}
    for f in files:
        if f.endswith(".py"):
            checks |= python_checks(tree, f)
    js = [f for f in files if f.endswith((".ts", ".tsx", ".js"))]
    if js:
        checks |= vitest_checks(tree, js)
    return checks


def latest_completed(model_dir: Path, test_id: str) -> Path | None:
    for run in sorted((model_dir / test_id).glob("*/"), reverse=True):
        result = run / "result.json"
        if result.exists() and json.loads(result.read_text(encoding="utf-8"))["status"] == "completed":
            return run
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tests", default=",".join(IMPL))
    parser.add_argument("--models", default="")
    args = parser.parse_args()
    models = args.models.split(",") if args.models else sorted(p.name for p in rs.RUNS.iterdir())
    rows = []
    for test_id in args.tests.split(","):
        dropped = set(rs.catalog_entry(test_id).get("dropped_checks", []))
        for model_key in models:
            run = latest_completed(rs.RUNS / model_key, test_id)
            if run is None:
                continue
            checks = score(test_id, run)
            (run / "checks.json").write_text(json.dumps(checks, indent=1), encoding="utf-8")
            kept = {k: v for k, v in checks.items() if k not in dropped}
            passed = sum(kept.values())
            rows.append({
                "test": test_id, "model": rs.MODELS.get(model_key, model_key),
                "passed": passed, "total": len(kept), "all_pass": passed == len(kept),
                "failed": "; ".join(sorted(k for k, v in kept.items() if not v)),
                "run_dir": str(run),
            })  # fmt: skip
            print(f"{test_id[:2]} {model_key:9} {passed}/{len(kept)}", flush=True)
    redone = {(r["test"], r["model"]) for r in rows}
    if OUT.exists():  # keep earlier rows for tests and models not rescored this time
        kept_rows = [r for r in csv.DictReader(OUT.open(encoding="utf-8"))
                     if (r["test"], r["model"]) not in redone]
        rows = kept_rows + rows
    rows.sort(key=lambda r: (IMPL.index(r["test"]), r["model"]))
    with OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
