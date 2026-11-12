# Open-weight roles through the Claude adapter

Approved 2026-11-11: fix spike gaps 1, 2 and 4 from [`spike-results.md`](./spike-results.md).

## Goal

Any dev-orch role can be pointed at an open-weight model through a setting in
`.ai/project.yaml`, with no workaround in the target repository. Write roles can edit
files and run the project's own test commands inside their isolated worktree, and the
recorded cost is the provider's real charge, not a Claude-priced estimate.

## Changes

1. **Write permission (gap 1).** `adapters/claude.py`: for roles that may write files
   (implementer and its repair passes), auto-approve file edits in the worktree
   (`--permission-mode acceptEdits`). Also pre-approve exactly the project's declared
   validation commands, so the agent can run its own tests. No other shell command is
   pre-approved, so `git push` or network commands still can't run unattended.
2. **Pass the validation commands to the adapter.** `adapters/registry.py` and
   `adapters/base.py`: write-role requests carry the project's validation commands
   from `project.yaml`, so step 1 knows exactly what to allow.
3. **Per-role endpoint setting (gap 4).** `config/models.py`: a role may add
   `endpoint: {base_url: ..., api_key_env: OPENROUTER_API_KEY}`. The key itself never
   appears in the file, only the name of the environment variable holding it. The
   setting is rejected at load time on any adapter other than `claude`.
4. **Route the call.** `adapters/claude.py`: when a role has an endpoint, its subprocess
   gets the base URL, the key, an empty Anthropic key, every model slot set to the role's
   model, and non-essential traffic off. These are the same settings the spike used. If the
   named environment variable is missing or empty, the call **fails before starting**
   rather than falling back to your Claude subscription.
5. **Honest cost (gap 2).** `adapters/claude.py`: for endpoint roles, discard the Claude
   program's cost figure. When the endpoint is OpenRouter, read the key's spend before and
   after the call and record the difference with `cost_source: openrouter_key_delta`.
   Otherwise record cost as unknown, never as a Claude-priced number.
6. **Tests** in `tests/`, covering the behaviour above with no network calls.
7. **Re-run the spike** on Qwen3.8-27B with the endpoint in `project.yaml`, after removing
   the scratch repo's `.claude/settings.json`. Add the outcome to `spike-results.md`.

## Done when

- `.venv/bin/python -m pytest -p no:cacheprovider` passes, with new tests showing:
  - a write role's command has `--permission-mode acceptEdits` and allows only the
    declared validation commands;
  - read-only roles' commands are unchanged;
  - an endpoint role's subprocess environment has the base URL and key, and the
    Anthropic key empty;
  - an endpoint role with its key variable unset fails before launching anything;
  - an `endpoint` on a `codex` role is rejected when the config loads;
  - an endpoint role's recorded cost is the key-spend difference, or `null` when there's
    no OpenRouter endpoint.
- `.venv/bin/ruff check --no-cache src tests` and `.venv/bin/ruff format --check --no-cache src tests` pass.
- The re-run spike reaches `COMPLETE_LOCAL` on the standard `divide` task without the
  workaround. Its recorded cost is within 10% of OpenRouter's counter for that run.
- Existing runs with no `endpoint` setting build exactly the same commands as before
  (covered by the unchanged existing adapter tests).

## Risks

- **Running two jobs at once on the same key mixes their costs.** The before-and-after
  difference counts both jobs' spend. That's acceptable for screening; this is noted on the
  record, not fixed.
- **A target repo's own `.claude/settings.json` can widen permissions.** The Claude
  program combines project settings with the command-line flags. This is unchanged from
  today, and worth knowing before running real repos on Claude-adapter write roles.
