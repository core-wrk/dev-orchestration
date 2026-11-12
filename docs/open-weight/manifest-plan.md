# Stage 0: historical epic manifest

## Goal

One table of the roughly 16 historical epics, each with facts, a replayability grade, a
data-sensitivity flag and a proposed role in the test set (about 10 chosen). Read-only: no
model calls, no spend, no changes to other repositories.

## Changes

1. **Collect the epic list.** New script `docs/open-weight/manifest/build_manifest.py`
   starts from `docs/dev-orch-usage-summary.json` (16 epics, their runs and repositories),
   then reads each run's `request.md`, `acceptance-criteria.json`, `manifest.json` and
   `events.jsonl` from the original repository. Output: one row per epic with the goal
   text, number of runs, review rounds, rejections, escalations, tokens, and elapsed time.
   Missing values stay blank, never zero.
2. **Grade replayability (A ready, B repairable, C not replayable).** For each epic, check
   that its starting commit still exists, that its test commands exist at that commit, and
   that dependencies are pinned (lock files). Read-only `git` commands only.
3. **Flag sensitive data.** Most epics come from the ClaimCode repositories (payer rules
   and claims), so assume risk. The script scans the request, criteria and diffs for secret-
   like strings and personal-data patterns, and marks each epic `clear`, `needs review` or
   `exclude`. No epic is approved for sending outside this machine by the script; that is
   your decision, per epic, in step 6.
4. **Score by hand, only what we can measure.** Fill in the stress dimensions from
   `epic-selection.md` as low, medium or high from the step 1 numbers.
   Anything not measurable stays `unknown`.
5. **Propose the test set.** Fill the six slots in `epic-selection.md` §6, name empty slots
   as gaps, and propose development, model-selection or sealed-holdout groups. Related
   epics stay together.
6. **Review with you.** I present the table with a one-line reason per grade. You approve,
   change, or exclude each epic, and mark which are cleared to be sent to an outside
   provider.
7. **Define each chosen epic's pass test.** For each selected epic, name the independent
   check that decides success (for example, the tests at its final commit plus its
   acceptance criteria), and estimate replay cost from historical tokens at OpenRouter prices.

## Done when

- `.venv/bin/python docs/open-weight/manifest/build_manifest.py` exits 0 and writes
  `docs/open-weight/manifest/epics.csv` with one row per epic in the usage summary (16
  expected; any difference is explained in the report).
- Every row has a replayability grade, a sensitivity flag and either a slot or
  `unselected`.
- `docs/open-weight/manifest/report.md` lists the proposed 8–12 epics, the empty slots and
  the exclusions with reasons.
- `git -C <repo> status --short` is unchanged for every source repository after the run.
- No model call is made, so OpenRouter spend stays at $0.29.

## Risks

- **ClaimCode content may include payer rules or client details.** Mitigation: nothing is
  uploaded in this stage, and sending any epic outside the machine requires your explicit
  per-epic approval in step 6.
- **Old runs may reference deleted commits.** Those epics grade C, not guessed at.
- **Epics 076–081 have no token data.** Their cost forecast is marked unknown.
