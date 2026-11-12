# Stage 0.5 spike: run every role on an open-weight model

## Goal

Find out whether today's dev-orch can run one small task from start to finish with
every role (classifier, planner, plan reviewer, reconciler, implementer, reviewer,
verifier) answered by a hosted open-weight model, with no code changes. The answer picks
the route for the real adapter work.

## Background

Dev-orch launches the Claude and Codex command-line programs and passes them the
computer's environment settings unchanged. The Claude program can be told to send its
requests to a different server via the `ANTHROPIC_BASE_URL` setting. OpenRouter accepts
Anthropic-format requests at `https://openrouter.ai/api` and forwards them to open-weight
models, so no local proxy is needed. If that works, there's no code to write for the spike.

Models: **Qwen3.8-27B** (`qwen/qwen3.8-27b`, fits a 64 GB Mac mini) first, then
**Nemotron 3 Super** (`nvidia/nemotron-3-super-120b-a12b`, fits a 128 GB Studio).
The Codex path is harder: dev-orch passes `--ignore-user-config`, so pointing it
elsewhere likely needs a code change. We try the Claude route first.

## Changes

1. **Scratch project.** Create a throwaway repository outside this repo with synthetic
   code only, a passing test command, and `dev-orch init`. No real or client code.
2. **Routing.** Point the Claude program at OpenRouter via environment settings, with
   every model slot (including the background "small/fast" one) set to the open-weight
   model. The key carries a hard $20 credit limit.
3. **Role bindings.** In the scratch project's `.ai/project.yaml`, set every role to
   `adapter: claude` and the open-weight model name. Repeat steps 4–5 for the second model.
4. **Trivial task.** Run `dev-orch` on a one-line change (for example, add a function and
   its test), then a standard-tier task so planning and both reviews run.
5. **Record results.** For each role: valid structured answer (yes/no), tool calls
   worked, scope checks still enforced, usage recorded, retries or failures.
6. **Codex route, only if step 4 fails.** Check whether Codex `-c` overrides can name a
   custom provider despite `--ignore-user-config`; record findings, do not change code.
7. **Write up** in `docs/open-weight/spike-results.md`: what worked per role, cost, and
   the recommended adapter route.

## Done when

- `dev-orch` finishes the trivial task with status `COMPLETE_LOCAL` in the scratch repo,
  or the write-up names the first role that failed and why.
- OpenRouter's activity log for the key shows only open-weight model IDs, with no
  `anthropic/` or `openai/gpt-` model, and the run's usage records agree.
- `docs/open-weight/spike-results.md` exists with a per-role pass/fail table and a
  recommended route: reuse existing CLI, new adapter, or own tool loop.
- Total spend is under the approved cap.

## Risks

- **Silent fallback to Claude.** If the routing setting is ignored, the Claude program
  could use your subscription. Mitigation: one direct test call first, checked against
  OpenRouter's usage counter, before running dev-orch.
- **Structured output.** The Claude program's `--json-schema` mode may not survive
  translation to another model. That's a finding, not a reason to stop. Note it and try
  the remaining roles.

## Decisions needed before starting

- Which hosted provider and model (needs tool calling and at least 64K context).
- Spending cap for the spike: **$20** (decided 2026-11-11).
