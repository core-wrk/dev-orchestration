# Plan: a required switch between the subscription and hosted DeepSeek

## Goal

Every dev-orch command that starts or continues model work must name one path. `--path
subscription` runs Claude and Codex through your plans, as today. `--path deepseek` runs all
seven roles on hosted DeepSeek through OpenRouter. Leaving it out is an error. A run never mixes
the paths or falls back from one to the other.

## Changes

1. **`adapters/registry.py`: two named sets of role settings.** `subscription` is today's
   defaults, unchanged. `deepseek` puts all seven roles on the Claude program, pointed at
   OpenRouter with the `@preset/dorch-deepseek` model, the key read from `OPENROUTER_API_KEY`, and
   the Stage 1B timeouts. `default_registry` takes the path and starts from that set.
2. **Same file: refuse a mixed result.** After global and project role overrides are applied,
   `deepseek` requires every role on the Claude program with an endpoint, and `subscription`
   allows no endpoint on any role. A project file cannot quietly reroute a run. The error names the role.
3. **`config/models.py`: one optional global setting,** `deepseek_model`, defaulting to
   `@preset/dorch-deepseek`, so the preset can be renamed without code changes.
4. **`cli.py`: a required `--path` option** on run, resume, restart, retry, approve and every
   other command that builds the registry. Leaving it out prints both choices and stops. Each
   start prints the path, and for `deepseek` the preset. Cloud-linked runs accept only
   `subscription`.
5. **Resuming on the wrong path.** The saved-role check already refuses a resume whose roles
   differ from the run's. Add a hint to that error: "this run was started on a different
   --path".
6. **`README.md`: a short section** on what each path needs (vendor logins, or
   `OPENROUTER_API_KEY` and the presets), and that `deepseek` sends repository contents to
   OpenRouter's zero-retention providers.
7. **Tests:** add the cases below, and add `--path subscription` to existing CLI tests that call
   `run`.

## Done when

- `.venv/bin/dev-orch run "x" --goal g` exits non-zero and names both paths.
- `.venv/bin/python -m pytest -p no:cacheprovider` passes, including new tests that show:
  `subscription` equals today's defaults; `deepseek` gives seven Claude-with-endpoint roles; a
  project role pinned to Codex is refused under `deepseek`; `deepseek` with no
  `OPENROUTER_API_KEY` stops before launching anything; a resume on the other path is refused
  with the hint.
- `.venv/bin/ruff check --no-cache src tests` and `.venv/bin/ruff format --check --no-cache src
  tests` pass.
- One real run of the Stage 1B I1 snapshot with `--path deepseek` completes, and its saved
  `roles.json` names the preset (about $0.22).

## Risks

- **Existing callers break until updated.** Scripts and the Stage 1B harness call `dev-orch run`
  with no path. `replay.py` gets `--path deepseek`. The scheduler and cloud flows are checked
  for any relaunch that would drop the flag.
- **The preset lives outside dev-orch.** If it is deleted, runs fail at launch, visibly.
- **DeepSeek cost figures come from the key's shared spend counter,** so two runs at once mix
  their costs.

## Not in this change

A Qwen path, a `doctor` check per path, changing which role uses which model, other providers.
