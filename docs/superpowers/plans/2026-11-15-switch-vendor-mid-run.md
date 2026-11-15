# Plan: switch a run to another vendor partway through

## Goal

When a run pauses or fails because one subscription ran out, you can continue
the same run on another vendor instead of starting over. Work already done and
checked (classification, the approved plan, reviews, the worker's edits) is
kept. Only the stages still to run use the new vendor.

Resume refusing a changed vendor stays the default. Switching takes a
deliberate extra flag and is written into the run's history.

## Changes

1. **`cli.py`.** Add `--switch-vendor` to `resume` and `restart`. With it,
   `--vendor` may differ from the vendor the run started on. Without it, a
   different vendor is still refused, and the error now suggests the flag.
2. **`workflow/checkpoints.py`.** With the flag, the resume check skips the
   vendor and role-assignment comparison only. Every other check still applies:
   - the plan and the scope;
   - the worktree contents and the saved change snapshot;
   - the validation inputs;
   - the path. Moving between subscription and DeepSeek stays out of scope.
3. **Recording the switch.** Before the next stage starts, the run saves:
   - a `vendor_switched` event naming the old and new vendor, the stage it resumes at, and each role's old and new model;
   - the new vendor and roles in the manifest, which `status`, the scheduler and later resumes read;
   - the old `roles.json`, as `roles-before-switch-N.json`.

   Each stage already records its provider and model, so the history shows which vendor did which work.
4. **Scheduler.** A run waiting for a usage reset leaves the wake-up list once
   it is switched and resumed by hand, so it is never resumed again on the old
   vendor.
5. **README.** A short "Switching vendor mid-run" section: the command, and
   what is and isn't kept.
6. **Tests, then one real check.** Tests cover:
   - the refusal without the flag;
   - a switch with it, and its recorded event;
   - the path staying locked;
   - the scheduler entry being cleared.

   Then a real run: start I1 on `--vendor codex`, stop it after planning, and
   resume with `--vendor antigravity --switch-vendor` to the end.

## Done when

- `.venv/bin/python -m pytest -p no:cacheprovider` passes; both ruff checks are clean.
- `dev-orch resume RUN --path subscription --vendor claude`, on a run started on
  `codex`, exits 1 with a message naming `--switch-vendor`.
- The real I1 run finishes `COMPLETE_LOCAL`, and its `events.jsonl` has one
  `vendor_switched` event. Stages before it show `codex` as provider; stages
  after it show `antigravity`.

## Risks

- **Mixed reviewers.** A plan approved by one vendor's reviewer is carried out
  and checked by another. That's deliberate, since the plan was already
  approved, and the event makes it visible.
- **Weaker finishing models.** Moving from Claude to Gemini Flash partway may
  lower quality. Final verification still runs, so a weak result can still
  fail rather than pass quietly.

## Not included

Switching automatically when a quota runs out. That needs a preferred vendor
order and quota readings dev-orch can't get for Antigravity: a separate goal.
