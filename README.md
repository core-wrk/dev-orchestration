
# Dev Orchestration

Copyright 2026 Core Wrk LLC. Licensed under the [Apache License 2.0](LICENSE).

Dev Orchestration (`dev-orch`) coordinates coding-agent work in a local Git
repository. It classifies a request, prepares an isolated worktree, runs the
appropriate planning, implementation, validation, review, and verification
stages, and records the run and its evidence. The workflow depends on the
task tier and the repository's configuration. A successful run can create a
local commit; it does not push, merge, or deploy.

## Install and prepare a repository

Python 3.13 or later and Git are required. Install this project into a virtual
environment, then prepare a project configuration for the repository where
you want to run it:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
. .venv/bin/activate
cd /path/to/target-repository
dev-orch init --config /path/to/prepared-project.yaml
dev-orch doctor
```

Alternatively, invoke the installed `dev-orch` binary by its absolute path.
`init` creates `AGENTS.md`, `.ai/project.yaml`, and `.ai/context.md`
in the current repository. It requires a prepared configuration; it does not
discover a complete contract automatically. `--force` can regenerate the
first two files, with checks for uncommitted changes. `.ai/context.md` is
created only when missing. Run `init` from the target repository, and use
`dev-orch doctor` to check its contract and local tools.

The configuration declares the allowed modification scope, validation gates,
context sources, approval settings, and optional role overrides. The scope and
context-source rules serve different purposes. Configure validation commands
that are appropriate for the project. Commands containing `deploy`, `wrangler`,
`publish`, `push`, `merge`, or `release` are refused.

A minimal starting configuration is shown below. Adjust the scope and replace
the example gate with commands that have been verified in the target project.
The `required_for` values determine which tiers run each gate.

```yaml
schema_version: '1.0'
project:
  name: my-project
  class: internal_utility
scope:
  include: ['src/', 'tests/', 'README.md']
  exclude: ['.git/', '.ai/']
validation:
  test:
    command: python -m pytest
    required_for: [trivial, standard, substantial]
```

## Start and inspect a run

Start from a clean Git checkout and give each task a stable goal ID. Explicit
acceptance criteria make the final verification easier to evaluate:

```sh
dev-orch run 'Describe the change' --goal example-1 \
  --criterion 'Describe an observable result' --path subscription --allow-subscription
dev-orch runs
dev-orch status RUN_ID
dev-orch review-branch RUN_ID --into main
```

`--goal` is required. `--plan` imports an external plan, `--tier` overrides
classification, and `--criterion` can be repeated. A lower tier requires
`--downgrade-reason`. The default path is `deepseek`, so choose a path
explicitly when you want to use a subscription. Use `dev-orch run --help` for
the full list of options.

Runs save their records under `.ai/runs/`. By default, implementation worktrees
are created under `~/.dev-orchestration/worktrees/`. `status` shows the current
state and next action. `review-branch` reports the run's changed files from its
starting commit and compares them with the target
branch. It does not merge the run.

Trivial runs execute, validate, and verify without a separate implementation
review. Standard and substantial runs add planning, plan review,
reconciliation, and implementation review. Substantial runs include an
approval stage, with human approval controlled by project policy and disabled
by default. `high_risk` has no implemented execution path and is escalated.

`resume` continues an interrupted run, `retry` relaunches an eligible failed
run, and `restart` rechecks an existing implementation in a linked run. Use
`cancel`, `cleanup-run`, `usage`, and `scheduler` as needed. `cloud` links a
subscription run to a cloud session, and `approve` approves a saved plan for
such a linked run. Each command provides its own `--help`.

## Choosing a run path

Every command that starts or continues model work (`run`, `resume`, `restart`,
`retry`, `approve`) takes `--path`, which defaults to `deepseek`. Each start prints
which provider does each role. Resuming a run that started on another path needs
that path named, for example `--path subscription`.

Work that spends a subscription plan is opt-in, one command at a time. Those five
commands refuse it unless you add `--allow-subscription`, and then ask a yes/no
question at the terminal that defaults to no. An empty answer, `n`, or no terminal
at all refuses, and nothing is created or run. `--path deepseek` never asks,
because every role is on OpenRouter. `--path custom` asks for the roles you left
on a subscription. The opt-in is per command, so a script or an agent that omits
the flag is refused rather than quietly spending your allowance. The unattended
scheduler is treated the same way: it has no terminal, so a subscription run that
pauses on a usage limit no longer resumes itself — resume it by hand.

- `--path subscription` runs Claude and Codex through your own plans, as before.
  It needs the `claude` and `codex` programs, signed in. It refuses any role
  assigned to DeepSeek.
- `--path deepseek` runs all seven roles on hosted DeepSeek through OpenRouter,
  using the `claude` program pointed at OpenRouter. It needs `OPENROUTER_API_KEY`,
  taken from the environment or, on macOS, from the login keychain item with
  service `OPENROUTER_API_KEY`. It stops before launching anything without it. It refuses any role
  assigned elsewhere.
- `--path custom` starts from the subscription roles and applies your own
  assignments from `~/.dev-orchestration/config.yaml` and `.ai/project.yaml`
  (project wins). At least one role must be on DeepSeek; otherwise use
  `subscription`. Example `.ai/project.yaml` block:

  ```yaml
  roles:
    implementation_worker:
      adapter: deepseek
    verifier:
      adapter: codex
      model: luna
  ```

`adapter: deepseek` uses the OpenRouter model named by `deepseek_model` in
`~/.dev-orchestration/config.yaml` (default `@preset/dorch-deepseek`). That
preset must exist in the OpenRouter account being used, or `deepseek_model`
must be set to an available model or preset. DeepSeek roles send their supplied
request, plan, code, and context to OpenRouter's providers. The application
cannot verify an OpenRouter preset's provider routing or retention settings.

A run keeps its path. Resuming, restarting or retrying it on a different path is
refused. `status` and the scheduler read the path the run was started on. Only
`subscription` runs can be linked to a cloud session.

### Choosing a vendor on the subscription path

When one subscription has run out, `--path subscription --vendor NAME` starts runs
on another. `--vendor` is optional and only allowed with `--path subscription`.

| `--vendor` | Planning and review | Every other role |
|---|---|---|
| `mix` (default) | Claude Opus plans and reviews implementation; Codex Sol reviews plans | Codex Luna classifies, implements and verifies; Claude Sonnet reconciles plans |
| `claude` | Claude Opus | Claude Sonnet |
| `codex` | Codex Sol | Codex Luna |
| `antigravity` | Gemini 4 Neon plans; Gemini 4 Carbon reviews, high effort | Gemini 4 Neon implements; Gemini 4 Hydrogen handles the remaining roles, with low effort for classification and high effort otherwise |

Your own role settings still apply on top. In a one-vendor mode, a setting that
puts a role on another vendor is refused, naming the role. `adapter: antigravity`
can also be used in your own role settings, including under `--path custom`.

The `antigravity` vendor drives Google's `agy` command-line tool (found on `PATH`
or at `~/.gemini/bin/agy`) on your Antigravity plan; `dev-orch doctor` checks it.
Reviewers run in its plan mode, which refuses file edits. The worker may edit files
and run only the project's validation commands and read-only commands, as the
Claude worker does; the prompt lists those commands. Every role may read files
under your home folder (for example the decisions register), not only its working
folder.

Limits:

- A run keeps its vendor unless you ask to switch it (see below). A run started on
  Codex cannot be resumed on Claude without `--switch-vendor`.
- dev-orch cannot read the Antigravity quota ahead of time. When `agy` reports the quota is used up, the run pauses until the reset time it gives (like Claude and Codex), or you can switch vendor.
- If the Antigravity worker tries a command outside its allow-list, `agy` ends the
  turn with an empty reply and the run fails with that refusal recorded.

### Switching vendor mid-run

When a subscription runs out partway through a run, continue the same run on another
vendor instead of starting over:

```text
dev-orch resume RUN --path subscription --allow-subscription --vendor antigravity --switch-vendor
dev-orch restart RUN --path subscription --allow-subscription --vendor antigravity --switch-vendor --reason "..."
```

Without `--switch-vendor`, a different `--vendor` is refused and the message names the
flag. `--path` can never be switched.

Kept: every stage already done and checked, the approved plan, the scope, the saved
code changes, and the validation inputs. All of those are checked as before.

Changed: only the stages still to run use the new vendor. The run's saved role settings
(`roles.json`) and vendor in its manifest are replaced, and the old settings are kept
as `roles-before-switch-N.json`. One `vendor_switched` event in `events.jsonl` records
the old and new vendor, the stage resumed at, and each role's old and new model.
`restart` does the same for the new linked run and keeps the source run's roles as
`roles-before-switch-1.json`. A run waiting in the scheduler's wake-up queue is removed
from it, so it is never woken on the old vendor.

Not kept: plan approval or review by the old vendor's models is not redone, so one
vendor's reviewer may have approved a plan that another vendor carries out. Final
verification still runs on the new vendor.

## Adding a model provider

A provider is one adapter file plus a few registrations:

1. Add `src/dev_orchestration/adapters/<name>.py` with a class that implements the
   `AgentAdapter` protocol in `adapters/base.py` (`healthcheck`, `run`, `supports`,
   `observe_usage`). Use `adapters/antigravity.py` as the model.
2. Declare `read_only_review` in `supports()` only if the provider has a real
   read-only mode. The registry refuses to bind the six read-only roles to an
   adapter that does not, so a provider without one can only take
   `implementation_worker`.
3. In `adapters/registry.py`, add a `Vendor` value, a `VENDOR_ROLES` entry, and the
   adapter in `default_registry`. Add the adapter's health check to `doctor.py`.
4. Add tests beside `tests/adapters/test_vendor.py`, using `FakeAdapter` for
   anything that would otherwise call the provider. Tests marked `live` are skipped
   by default.
5. Run `ruff check .` and `python -m pytest` before opening a pull request. CI runs
   the same two commands.

Optional: `DEV_ORCH_DECISIONS_REGISTER` names a file that `dev-orch init` links from
the generated `AGENTS.md`. Without it, that section is left out.

## Releasing

The optional promotion workflow installs a frozen copy of `dev-orch` for other
repos and the scheduler. An editable virtual-environment installation continues
to run the checkout's live code.

- `dev-orch` is the frozen copy. It changes only when you run `dev-orch-dev promote`,
  which installs the latest commit (uncommitted edits are ignored) and switches to it.
- `dev-orch-dev` points to this checkout's live virtual environment when it
  exists at promotion time. Use it to try changes.
- `dev-orch --version` shows which commit the frozen copy came from.

## Recovering an implementation

`dev-orch restart RUN_ID --path PATH --reason "Describe the correction"` starts a linked
attempt from a failed or escalated run, carries its existing implementation into
a new isolated worktree, and runs validation, implementation review, and final
verification without repeating planning or asking an agent to edit the code.
Use `--patch PATH` to supply a complete replacement patch against the source
run's base.

`--from review` or `--from verification` skips earlier checks only when saved
evidence proves those checks passed against the identical diff. Otherwise the
command explains why and recommends `--from validation`. `--from remediation`
runs validation and review first, then allows the existing bounded remediation
loop to address actionable findings. `dev-orch status RUN_ID` reports eligible
restart stages for failed and escalated runs.

Repositories may declare ignored, untracked files used by validation in
`.ai/project.yaml` under `validation_files`. Dev-orch checks and hashes these
files before planning, copies them into the isolated worktree only while
validation runs, and records their hashes with validation evidence. `dev-orch
doctor` reports missing or invalid declarations. A changed input blocks resume
and restart. Restore the recorded bytes to recover the run, or start a fresh run
when the inputs are intentionally different.

Restart from validation also accepts changes to the command text of existing
validation gates. Gate names, tiers, timeouts, input files, scope, roles,
approval settings, and protected policy must remain unchanged. The linked run
records the old and new commands and produces fresh validation results.

## Validation readiness

Dev-orch checks the isolated worktree before it pays for a worker, and again before
each validation run. A required dependency directory (`required_validation_links`)
that is missing, or a program a gate names by path (`.venv/bin/python`,
`node_modules/.bin/vitest`) that is not there, stops the run as an environment
failure instead of after a repair round. A gate the shell could not start, because a
program it needs is not installed, is recorded as an environment failure too and
spends no repair rounds. That counts only when the shell itself says so: status 127
and the shell's own `sh: name: command not found` message naming the program. A gate
that runs and fails the change, an assertion or an import it cannot resolve, still
takes the normal repair path, however its output reads.

An acceptance criterion can bind itself to a registered gate by naming it:
`the linter passes [check:lint]`. The gate must be registered in `.ai/project.yaml`
and required for the run's tier, otherwise the run stops before the worker. Final
verification then receives that gate's command, exit code, and output from the
current worktree. Quoted commands in criteria that the evidence rules refuse are
reported as a run notice so an older plan can be corrected.

Validation commands, the quoted criterion commands dev-orch is allowed to run, and
the worker's own self-checks all see `DEV_ORCH_VALIDATION_TMPDIR`: a unique empty
directory outside the worktree, created for the step and removed afterwards whether
it succeeded, failed, or timed out. Point a build directory or a tool cache at it
instead of the worktree:

```text
$DEV_ORCH_VALIDATION_TMPDIR/build
$DEV_ORCH_VALIDATION_TMPDIR/.cache
```

Writes inside the worktree still have to pass the scope fence; the scratch
directory is the supported place for output that is not part of the change.

## Dependency discovery

Repositories can opt in with `context.dependency_discovery: true` in
`.ai/project.yaml`. The read-only dependency analyst runs after classification,
including for trivial tasks and imported plans. It searches only the files named
by `context.persistent` and files under declared `context.on_demand` roots, within
a bounded source budget. Its report records source hashes and is supplied to
planning, review, implementation, repair, and verification. Discovery can miss
relevant work; budget limits and inaccessible sources are reported, and findings
require independent evidence before they can block a run. The analyst uses the
verifier role binding unless `roles.dependency_analyst` is configured.
