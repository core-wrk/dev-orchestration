# Stage 1A: role capability screen

## Goal

Find out which open-weight models can do each dev-orch job (classify, plan, review a plan,
implement, review code, fix review findings, verify), using 30 small tests cut from our own
historical epics instead of full epic replays. The result is a per-role scorecard for 2–3
models and a recommended mix of models for Stage 1B, at no more than $15 of OpenRouter spend.

## Candidates

- **Qwen3.8-27B**: fits the $2,999 Mac mini.
- **Nemotron 3 Super (120B total, 12B active)**: fits the $5,099 Mac Studio.
- **Gemma 4 31B** (`google/gemma-4-31b-it`): fits the Mac mini. Chosen in step 1 because it
  supports tool calls, offers a zero-retention server, and is under 120B parameters (see
  `screen/results.md`). Larger models are out: passing with one gives no path to local hardware.

## Budget

| Limit | Amount |
|---|---|
| Whole stage | $18 (raised from $15 on 2026-11-12) |
| Per model | $5 |
| Per test | $0.60 |
| Retries per test | 1 |
| Time per test | 30 minutes (raised from 20 on 2026-11-12) |

Spent so far: $0.29. The $40 balance leaves about $24 for Stage 1B. The recorded cost runs
about 44% above OpenRouter's own counter, so these limits err on the safe side. Running out
of budget is recorded as `budget_exhausted`, not as a wrong answer.

## Changes

1. **Turn on zero data retention and raise the key limit (your two clicks, then my
   checks).** Zero data retention means the serving company keeps no copy of our prompts.
   You raise the key limit to $40 and turn on OpenRouter's account-wide "zero-retention
   servers only" privacy setting. I confirm that each candidate has a zero-retention server
   and that a test request succeeds under the setting. No ClaimCode material is sent before
   then. (The sensitivity scan found no secrets or personal data in these epics.)
2. **Build the 30 tests from the development epics only** (092, 091, 093, 094, 095, 081,
   088). The holdouts (014, AO-01) and the reserves stay untouched for Stage 1B.

   | Job | Tests | What decides pass |
   |---|---:|---|
   | Planning | 2 | Plan covers a fixed checklist of requirements; nothing out of scope |
   | Plan review | 2 | One flawed plan (planted mistakes), one clean plan; right verdict, mistakes found |
   | Final verification | 2 | A finished patch and a broken one; right verdict on each criterion |
   | Implementation | 6 | The epic's own tests, already shown to fail before and pass after |
   | Code review | 6 | Three correct patches (must accept), three with real or planted bugs (must catch) |
   | Fixing review findings | 5 | Broken patch plus valid feedback; failing tests pass, nothing else breaks |
   | Long-context recall | 4 | Long history with buried rules (from 088); rules obeyed, stale facts ignored |
   | Classification | 3 | Known size and risk tier from the historical run |

   This swaps the guide's "tool recovery" tests for classification, because the classifier
   is a role and recovery is covered by the fixing tests. Each test starts from a copy of the
   repository at the epic's starting commit, **with no git history**, so the model cannot
   look up the real answer. Answer keys are kept outside every repository the model can see.
   Patches leave out the `.ai/` run records.
3. **Write the answer keys and pass rules, then you approve them before any model runs.**
   Proposed rules for a model to advance in a role: no critical failure (it accepts a
   planted security bug, edits outside the allowed files, or gives invalid output twice);
   implementation at least 4 of 6; code review catches at least 2 of 3 bugs and wrongly
   rejects at most 1 of 3 correct patches; verification and classification all correct.
   Rules are locked before results are seen. Expect about 30 minutes of your time.
4. **Build the test runner** `docs/open-weight/screen/run_screen.py`. It uses dev-orch's
   real role instructions, the Claude adapter and the per-role `endpoint:` setting from the
   adapter work, so we test what Stage 1B will run. It writes one line per call to
   `docs/open-weight/screen/ledger.csv` (model, test, tokens, cost, time, outcome) and
   stops when any budget limit is reached. Test-based and verdict-based tests are graded
   automatically. Planning and long-context answers are graded by me against the
   checklist, and you spot-check them.
5. **Smoke round.** One test per job for each model (8 per model), starting with the
   non-ClaimCode material. A model that breaks a hard rule here stops, and its failures
   stay in the record.
6. **Full round.** The remaining 22 tests for each model still standing. Then, for the
   leading model only, repeat the two hardest implementation tests three times each to see
   whether results hold.
7. **Report** `docs/open-weight/screen/results.md`: a model-by-role scorecard, failures
   with evidence, cost per model checked against OpenRouter's counter, and the recommended
   model for each role in Stage 1B.

## Done when

- `.venv/bin/python -I docs/open-weight/screen/run_screen.py --dry-run` lists 30 tests, all
  from development epics. None is from 014, AO-01 or a reserve.
- No test folder contains a `.git` directory or any answer-key file.
- `docs/open-weight/screen/ledger.csv` has one row per model call, and its total is at or
  under $15.
- OpenRouter's key counter shows no more than $15.29 in total usage.
- `results.md` gives each candidate a pass, fail or `budget_exhausted` result for every
  role, with the evidence behind each fail.
- `.venv/bin/python -m pytest -p no:cacheprovider` still passes (874), and the source
  repositories' `git status --short` is unchanged.

## Risks

- **A test could leak its own answer**, for example through later commits. Mitigation: a
  copy with no history, and answer keys outside the test folder (step 2).
- **The cost estimate is high and not exact.** Mitigation: per-test limits, plus a check of
  the ledger against OpenRouter's counter after each round. The $40 key limit is the final
  backstop.
- **Planted bugs may be unrealistic.** Mitigation: each planted bug is marked as planted
  and written to look like a real past bug from the same epic.
