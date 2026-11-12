# Stage 0.5 spike results

**Date:** 2026-11-11. **Plan:** [`spike-plan.md`](./spike-plan.md). **Framework:** dev-orch `6ee5527`, Claude Code 2.1.312.
**Repo:** throwaway synthetic `calc` package (scratch folder, not kept). **Routing:** Claude CLI → OpenRouter Anthropic-format endpoint.

## Answer

Yes. Today's dev-orch can run every role on an open-weight model through the existing
Claude adapter, pointed at OpenRouter by environment settings. Both models completed a
trivial and a standard task to `COMPLETE_LOCAL`. It needed **one workaround** (edit
permission, below) and gives **wrong cost numbers**. Neither is a model problem.

## Results

| Task | Model | Outcome | Notes |
|---|---|---|---|
| Trivial `subtract` (attempt 1) | Qwen3.8-27B | `FAILED` | Edits refused by permission prompt; no change written |
| Trivial `subtract` | Qwen3.8-27B | `COMPLETE_LOCAL` | Correct 4-line change + test; 314K tokens |
| Standard `divide` | Qwen3.8-27B | `COMPLETE_LOCAL` | First-pass validation; plan matched code exactly; 520K tokens |
| Trivial `subtract` | Nemotron 3 Super | `COMPLETE_LOCAL` | 248K tokens |
| Standard `divide` | Nemotron 3 Super | `COMPLETE_LOCAL` | First edit broke the module docstring (syntax error); test gate caught it; one repair fixed it; 1.52M tokens |

Per role, both models:

| Role | Qwen3.8-27B | Nemotron 3 Super |
|---|---|---|
| Classifier | ✓ valid, correct tier | ✓ |
| Planner | ✓ clear, in scope | ✓ |
| Plan reviewer | ✓ PASS, no findings | ✓ PASS, no findings |
| Plan reconciler | not exercised | not exercised |
| Implementer | ✓ first pass | ✓ after one validation repair |
| Implementation reviewer | ✓ PASS, no findings | ✓ PASS, no findings |
| Final verifier | ✓ PASS, all criteria | ✓ PASS, all criteria |

Every structured answer was schema-valid on the first try. Every recorded model call
named only the open-weight model.

**Spend (OpenRouter's own counter):** $0.242 total. About $0.08 for Qwen, including the
probe and the failed first attempt, and about $0.16 for Nemotron.

## Gaps found in dev-orch

1. **Write roles cannot edit under the Claude adapter (blocker).**
   `src/dev_orchestration/adapters/claude.py` passes permission flags only for read-only
   roles. In headless mode, the implementer's edits are refused. This was never hit because
   the implementer has always been Codex. The spike's workaround was a committed
   `.claude/settings.json` in the scratch repo (`defaultMode: acceptEdits`). The real fix
   changes what a write-role agent may do, so it needs approval.
2. **Costs are wrong for open models (worth fixing).** The Claude CLI prices every token at
   Claude rates, so the run recorded about 20 times OpenRouter's actual charge. Cost must come
   from the provider, for example OpenRouter's per-generation cost.
3. **The worker could not run tests itself (worth fixing).** Nemotron reported that pytest
   "requires approval", so it handed in untested work and relied on the validation gate.
   This is related to gap 1.
4. **Routing lives only in environment variables (worth fixing).** One process environment
   means one model for all roles. Per-role models across different endpoints need the route
   in role configuration, not the shell.

## Not tested

- Plan reconciler, findings remediation, and whether reviewers **catch real defects**. Both
  reviews passed correct work, so this shows nothing about review quality (Stage 1A).
- Real repositories, long contexts, and multi-file changes.
- Provider pinning. OpenRouter chose the serving provider; results aren't yet a fixed
  configuration in the stage-gates sense.

## Recommended route

**Reuse the Claude adapter with an endpoint setting per role.** Don't build a new adapter or
a tool loop. It already handles tools, schemas, worktrees and usage. Needed changes, in order:
fix write permissions (gap 1), add optional per-role `base_url` and auth-token environment
settings that the adapter sets on its subprocess (gap 4), and take cost from the provider
(gap 2). Revisit if Stage 1A shows the Claude CLI's prompts or tool format hurt open-model
quality.

## Re-run after the adapter changes ([`adapter-plan.md`](./adapter-plan.md))

Standard `divide` task, Qwen3.8-27B, every role routed by an `endpoint:` setting in
`.ai/project.yaml`. No `.claude/settings.json`, no shell routing variables.

- **Outcome:** `COMPLETE_LOCAL`. Plan review, implementation review and final verification
  all PASS. The implementer edited files and ran its own checks with no workaround
  (gaps 1, 3 and 4 closed).
- **Cost (gap 2):** recorded cost is now a list-price estimate tagged
  `openrouter_list_price_estimate`, not the Claude-priced figure. Recorded: **$0.0698**.
  OpenRouter's counter for the same run, once settled: **$0.0485**. The estimate is about
  44% **high**, which misses the plan's 10% target. Likely cause: the catalog's default
  price differs from what the serving provider actually charged, and implicit caching.
  Treat the recorded figure as an upper bound. Per-call exact cost is not available from the
  Claude CLI; the key's own counter is exact but lags about 30 seconds.
- **Spend:** $0.049 for this run; $0.293 on the key in total.
