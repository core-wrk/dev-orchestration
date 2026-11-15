# Plan: one-vendor modes and an Antigravity adapter for `--path subscription`

## Goal

When one subscription runs out, you can start dev-orch runs on another.
`--path subscription` gets an optional `--vendor`: `mix` (today's Claude and
Codex split, the default), `claude`, `codex`, or `antigravity`. The last uses a
new adapter that drives Google's `agy` command-line tool on your Antigravity plan.

Already checked: `agy` 1.5.9 is installed. In scratch-folder probes, `-p` ran
one prompt with no window and returned JSON with token counts. Plan mode
refused to write files. Accept-edits mode wrote files and ran only allow-listed
commands. This account offers Gemini 3.8 Flash, not Gemini Pro.

## Changes

1. **New `adapters/antigravity.py`.** It runs `agy -p` with the model, effort
   and JSON output. Read-only roles use plan mode. The worker uses accept-edits
   and may run only the project's validation commands, the same fence the
   Claude worker has. It records token use.
2. **`registry.py`: one role set per vendor.**
   - `claude`: Opus plans and reviews; Sonnet does the rest.
   - `codex`: Sol plans and reviews; Luna does the rest.
   - `antigravity`: Gemini 3.8 Flash at high effort, low for the classifier.
   - Your own role settings still apply on top. In a one-vendor mode, a setting
     that puts a role on another vendor is refused, naming the role.
3. **`cli.py`.** `--vendor` on `run`, `resume`, `restart`, `retry` and
   `approve`, allowed only with `--path subscription`. The start-up role table
   shows it.
4. **Saved with the run.** Resuming with a different vendor is refused, as a
   different path is today. `status` and the scheduler read the saved choice.
5. **`--path custom`** accepts `adapter: antigravity` beside DeepSeek roles.
6. **`doctor` and README.** `doctor` checks `agy` is installed. The README
   gets the vendor table and the limits below.
7. **Tests, then one real run** of Stage 1B test I1 with `--vendor antigravity`.
   It uses the Google plan, with no OpenRouter spend.

## Done when

- `.venv/bin/python -m pytest -p no:cacheprovider` passes; both ruff checks are clean.
- `dev-orch-dev run "x" --goal g --path deepseek --vendor codex` exits 2, saying
  `--vendor` needs `--path subscription`.
- The real I1 run finishes `COMPLETE_LOCAL`. Its `roles.json` shows `antigravity`
  for all seven roles, and its manifest records the vendor.

## Limits

- **No switching mid-run.** A run started on Codex can't resume on Claude when
  Codex runs out, because resume checks the roles are unchanged. Loosening that
  check is the natural next goal, planned separately.
- **No Antigravity quota warning.** dev-orch reads Claude and Codex quotas, not
  Google's, so it can't pause an Antigravity run before the quota runs out.
- **A refused command ends the worker's turn.** `agy` then stops with an empty
  reply, and the run fails with a clear error.
- **Plan mode may write instead of answer.** In a probe it saved a plan file
  rather than replying. If reviewers do that, the adapter reads that file. The
  real run settles it.
