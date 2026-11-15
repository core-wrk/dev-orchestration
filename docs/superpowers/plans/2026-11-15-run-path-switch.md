# Plan: a required switch between the subscription, hosted DeepSeek, and a custom mix

## Goal

Every dev-orch command that starts or continues model work names one path. `--path
subscription` runs Claude and Codex through your plans, as today. `--path deepseek` runs all seven
roles on hosted DeepSeek through OpenRouter. `--path custom` lets you assign each role to Claude,
Codex or DeepSeek. Leaving the flag out is an error. A run never changes path part-way.

## Changes

1. **`config/models.py`: a role may say `adapter: deepseek`.** That is shorthand for the Claude
   program pointed at OpenRouter with the preset model and `OPENROUTER_API_KEY`. One optional
   global setting, `deepseek_model` (default `@preset/dorch-deepseek`), names the preset.
2. **`adapters/registry.py`: the three paths.** `subscription` is today's defaults, unchanged.
   `deepseek` puts all seven roles on DeepSeek with the Stage 1B timeouts. `custom` starts from the
   subscription defaults and applies your assignments from the existing global and project role
   config. `default_registry` takes the path and expands the shorthand.
3. **Same file: checks after assignments are applied.** `subscription` refuses a role on DeepSeek.
   `deepseek` refuses a role not on DeepSeek. `custom` refuses a setup with no DeepSeek role, so
   it cannot pass for a subscription run. Errors name the role.
4. **`cli.py`: a required `--path` option** on run, resume, restart, retry, approve and every
   other command that builds the registry. Each start prints the path and a role-to-provider
   table. Cloud-linked runs accept only `subscription`.
5. **Resuming on the wrong path** is already refused by the saved-role check. Add the hint "this
   run was started on a different --path".
6. **`README.md`:** what each path needs, an example `custom` role block, and that any DeepSeek
   role sends its context to OpenRouter's zero-retention providers.
7. **Tests:** the cases below, plus `--path subscription` on existing CLI tests that call `run`.

## Done when

- `.venv/bin/dev-orch run "x" --goal g` exits non-zero and names all three paths.
- `.venv/bin/python -m pytest -p no:cacheprovider` passes, including new tests that show:
  `subscription` equals today's defaults; `deepseek` gives seven DeepSeek roles; `custom` with
  planner on Claude, implementer on DeepSeek and verifier on Codex builds exactly that; `custom`
  with no DeepSeek role is refused; a DeepSeek role under `subscription` is refused; `deepseek`
  with no `OPENROUTER_API_KEY` stops before launching anything; a resume on another path is
  refused with the hint.
- Lint and format checks pass (`ruff check`, `ruff format --check` on `src tests`).
- A real `custom` run of the Stage 1B I1 snapshot, implementer on DeepSeek and the rest on Claude
  or Codex, completes and its `roles.json` shows the mix (about $0.10).

## Risks

- **Existing callers break until updated:** `replay.py` gets `--path deepseek`, and the scheduler
  and cloud flows are checked for any relaunch that drops the flag.
- **The preset lives in the OpenRouter console;** if deleted, DeepSeek roles fail at launch.
- **Cost is reported only for DeepSeek roles,** from the key's shared counter, so concurrent
  runs mix their figures.

## Not in this change

A Qwen path, a `doctor` check per path, other providers.
