# Dev-Orch Historical Epic Selection and Stage 0–1 Challenge Design

**Version:** 1.0 (proposed)  
**Date:** 2026-11-09  
**Status:** Candidate inventory and selection method; do not invent historical evidence  
**Companion:** [`stage-gates.md`](./stage-gates.md)

## 1. Purpose

Mine existing Dev-Orch/EPIC histories for a **small, diverse, high-information, low-cost** evaluation suite that challenges coding, code review, remediation, tool execution, long-context reasoning, and autonomous delivery. The objective is **absolute correctness, reliability, consistency, and utility**, not matching historical frontier-model outcomes.

Historical rejected iterations, escalations, and human rescues are sources of **challenge scenarios and potential root causes**, **not inherently proof that the historical implementation or reviewer was right**. Verify expectations independently.

**Initial sizing:** inventory *all available* historical runs without model inference; curate **8–12 unique epics**; extract **20–30 isolated challenges**; use **4–5 full epic replays** for top models; selectively expand to 8–12 unique epic replays. This is an economical *screening* suite, not a statistical demonstration of production-grade success rates.

**Pool size reality:** `docs/dev-orch-usage-summary.md` attributes runs to 16 epics, several with no usage data. With a pool that small, selection is a hand-scored table, not an optimizer: score D1–D12 by inspection, fill the slots in §6, and document gaps. The greedy algorithm in §7 applies only if the pool grows substantially.

## 2. Selection principles

1. **Maximize information per evaluation dollar.** Prefer replayable episodes covering several different failure mechanisms without redundant context.
2. **Preserve healthy controls.** Keep straightforward and routine success cases, so optimizations don't damage normal work.
3. **Stress actual framework demands.** Include coding depth, subtle reviews, repeated rejections, recovery, escalating context, extensive tools, long runtimes, and difficult or ambiguous requirements.
4. **Differentiate inherent task difficulty from framework pathology.** Excessive retries due to a faulty tool or contradictory review prompt are not proof the coding task requires a larger model. Historical runs used older framework versions; Phases 3a–4 (promoted `7bb00eb`) changed how review findings are repaired. Use historical churn (D4–D6) to find challenge scenarios, not as a measure of intrinsic difficulty.
5. **Make outcomes independently verifiable.** Each selected case needs reproducible starting state, traceable requirements, and acceptance oracle.
6. **Avoid leakage.** Use historical outputs as offline labels only; the candidate must not see future fixes/reviews unless it is explicitly a remediation checkpoint.
7. **Protect holdouts.** Keep related epics, revisions, and incidents together when splitting datasets.
8. **Respect security.** Redact secrets, credentials, customer or regulated data, and any provider-prohibited proprietary artifacts before managed API evaluation.

## 3. Stage 0 historical inventory (no model inference)

Scan run manifests, directories, logs, Git references, tool output, planning files, review records, escalations, and final verification. Do not assume a stable file naming convention: discover the repository's actual schema first.

For every historical epic, extract:

| Field | Meaning |
|---|---|
| `epic_id`, `project_id`, `case_family` | Stable IDs; link related epics or similar patches |
| `start_repo_sha`, `end_repo_sha`, environment/lockfiles | Exact reproducible starting point and dependencies |
| `scope`, requirement count, acceptance criteria | User objective, constraints, exceptions and target outcome |
| `languages`, modules/services, files touched | Implementation breadth and architecture boundaries |
| `implementation_attempts`, review rounds/rejections | Iterations and feedback history |
| `distinct_defects`, repeated defect IDs, regressions | Distinguish genuinely novel findings from repetitive rejection |
| `escalations`, fallback models, human rescue, final outcome | Recovery and autonomy history; reasons, not just counts |
| `tools`, command failures, tests, Git operations | Tool-use breadth and environment stability |
| `prompt_tokens`, output tokens, max context, history length | Observed context burden and approximate API replay cost |
| `wall_clock`, model call count, cost if logged | Duration and inferred workload; missing values remain unknown |
| `historical_patches`, test results, review comments | Offline reference evidence; do **not** leak as future answers |
| `data_sensitivity`, `replayability`, `oracle_quality` | Eligibility and confidence |

**Quality flags:** `complete`, `partial`, `unreplayable`, `missing_start_commit`, `missing_tests`, `unknown_token_usage`, `ground_truth_uncertain`, `contains_sensitive_data`, `environment_nondeterministic`, `related_to_training_case`. A case can be high-stress but **excluded** from full replay if the baseline state or oracle cannot be reconstructed.

## 4. Twelve characterization dimensions

Score each axis **0–5** only when measurable; preserve `unknown` separately from a genuine score of zero. A rank of 5 should be tied to the upper tail of your *actual inventory*, not hard-coded arbitrary numbers. Keep raw measures and scoring thresholds in the cohort manifest.

| # | Axis | Source features | Extreme evidence to seek |
|---|---|---|---|
| **D1** | Codebase/architecture breadth | packages, services, language count, dependencies | Change crosses modules/services or public interfaces |
| **D2** | Implementation change depth | files touched, migrations, refactor, concurrency, state | Large coherent cross-cutting change with interactions |
| **D3** | Requirement/constraint complexity | acceptance clauses, exceptions, ambiguity, conflicting limits | Many interacting constraints or underspecified choices |
| **D4** | Review churn | review cycles, reject/accept outcomes | ≥3 rejections, recurring cycles, no convergence |
| **D5** | Remediation difficulty | repeated findings, regression introductions, failed test fixes | Same defect survives corrections; fixes break prior functionality |
| **D6** | Escalation and autonomy | vendor tier changes, human rescue, reopenings | Multiple escalations or human intervention to complete |
| **D7** | Review sophistication | security, architecture, subtle logic, adversarial defects | Correctness not caught by simple unit tests |
| **D8** | Prompt/context volume | peak actual prompt tokens, total inputs, retrieved files | 32K/64K/128K+ context; near target model limit |
| **D9** | Context continuity/relevance | turns since constraint introduced, summarizations, stale state | Early instruction required late; obsolete versions conflict |
| **D10** | Tool-chain complexity | tools and commands, dependent operations, failures | Many file/test/git operations with recovery dependencies |
| **D11** | Long-horizon endurance | elapsed time, model calls, cycles, persisted state | Multi-hour or many-turn workflows with decisions to retain |
| **D12** | Memory/resource pressure | model weights if known, KV/cache budget, large outputs | High prefill and KV cache, truncation/OOM risk |

**D8, D9, and D12 must not be collapsed.** A long prompt is not the same as needing a long context; model memory demands also depend on architecture, quantization, KV cache and runtime. The inventory can identify context stress, but actual VRAM/unified-memory pressure is measured later in Stage 2.

## 5. Scoring anchors and root-cause labels

Indicative 0–5 scale: `0 absent`, `1 low`, `2 below typical`, `3 material`, `4 high (~top quintile)`, `5 extreme (~top 5%)`. Use percentile thresholds only if inventory size and distribution justify them. Otherwise manually anchor to observable events. Do not sum unknown dimensions as zeros.

Additionally assign independent **root-cause hypotheses** (multi-label):

- `model_reasoning_or_coding` — incorrect logic, inadequate decomposition, hallucinated interfaces.
- `review_quality` — valid patch rejected; critical defect missed; conflicting reviewer expectations.
- `context_management` — lost requirements, outdated state, irrelevant logs crowding context.
- `orchestration_policy` — retry escalation rules, prompt conflicts, ineffective handoffs.
- `tool_or_environment` — unreliable tests, permissions, dependencies, flaky commands.
- `requirements_oracle` — missing acceptance rule, ambiguous objective, incorrect test.
- `resource_limits` — context exhaustion, timeout, OOM, excessive generated output.
- `unknown_or_mixed` — not adjudicated.

Treat labels as hypotheses until checked against commits, tests, and observed logs. A historically escalated epic is not necessarily intrinsically hard.

## 6. Target 8–12-epic selection (mutually exclusive primary slots)

Start with **10 unique epics** if inventory supports them; allow **8–12** depending on replay quality and overlap. Assign each to one primary category and multiple stress labels:

| Primary category | Target count in 10 | Selection rationale |
|---|---:|---|
| Routine/first-pass successful | 2 | Control task competence and avoid unnecessary extra churn |
| Complex architecture/cross-module | 2 | Deep coding, dependencies, test/contract behavior |
| Multi-rejection/review-churn | 2 | Reviewer calibration, feedback interpretation, convergence |
| Regression/recovery | 1 | Debugging after a fix introduced new failures |
| Escalated/human-rescued | 1 | Historically stuck case; bound autonomous recovery |
| Extreme context/long-horizon | 2 | Long prompt, late instruction retrieval, sustained tool state |
| **Total** | **10** | Stress-enriched, not production-representative |

**Overlap targets within the 10:** ≥3 compound-stress cases with three dimensions scored 4–5; ≥2 difficult reviewer cases with independently labeled defects; ≥2 cases with high context *required* (not merely verbose history); ≥1 high-tool-failure/recovery case; ≥1 case with security/invariant constraints if appropriate to approved scope. Where inventory lacks a category, document the gap rather than manufacturing a case.

**Alternative:** keep an additional 2 reserve epics for missing strata, failed reproducibility, or unforeseen high-value scenarios, without automatically running them through paid APIs.

## 7. Efficient selection algorithm

**Step 1: Eligibility filters**
- Usable repo snapshot and environment; objective traceable; no unmitigated sensitive-data exposure; independent oracle possible.
- Score replayability `A=ready`, `B=repairable`, `C=not currently replayable`. Prefer A for full epic replay; B may still supply isolated review challenges.

**Step 2: Coverage matrix**
- Mark D1–D12 high (`≥4`), moderate (`2–3`), or low (`0–1`) for each eligible case.
- Add categorical labels for failure cause, language, repo, change type, role, and risk tier.
- Display coverage gaps and pairwise stress combinations (e.g., D2×D8, D4×D5, D6×D9, D7×D10).

**Step 3: Estimate expense**
- From logs estimate input, output, number of model calls, retries, and maximum context; distinguish actual recorded consumption from guessed values.
- Compute projected managed API cost using current provider rates and an upper bound for retries; estimate human review and test-execution time separately.
- Mark cases with disproportionate token spend or high runtime variance for **isolated challenge extraction**, not automatic full replay.

**Step 4: Select cases**
- Begin with mandatory routine and difficult-review controls.
- Greedily add cases that cover the largest number of *uncovered* important stress axes and their combinations per estimated dollar, subject to minimum category and repo diversity.
- Penalize near-duplicate patch families and cases with weak oracles/replayability; manually inspect high-ranking cases before freezing.
- Require at least one case that reveals false-rejection risk, not only failure-to-implement risk.

**Step 5: Freeze partitions**
- Reserve calibration/development cases and sealed qualification cases by **task family**, not individual review attempt.
- For 10 epics, an illustrative split is **6 development/model-selection + 2 qualification + 2 reserves**. Because 2 holdout epics cannot establish statistical reliability, clearly mark all resulting decisions as provisional.

## 8. Challenge extraction for Stage 1A (20–30 tests)

Extract multiple **task-level** tests from the selected epics, instead of replaying entire expensive histories for every model.

| Challenge type | Suggested count (30 total) | Input | Independent success oracle |
|---|---:|---|---|
| Planning | 2 | Frozen goal + repo context | Plan covers known requirements; no out-of-scope steps |
| Plan review | 2 | Frozen plan with known/seeded defects, plus one clean plan | Correct accept/reject; defects found |
| Final verification | 2 | Patch + criteria with known per-criterion outcomes | Correct per-criterion verdicts |
| Initial implementation | 6 | Clean historical commit + requirements + allowed tools | Tests, contracts, reviewable patch |
| Frozen code review | 6 | Historical correct/incorrect patch + task spec | Adjudicated defect list, correct accept/reject |
| Targeted remediation | 5 | Faulty patch + valid review feedback | Previously failing tests fixed; no regressions |
| Context fidelity | 4 | Long prompt/repo/history with known required constraints | Exact constraints obeyed; no stale-state errors |
| Tool/recovery decision | 3 | Failed command/test trace + current repo state | Correct next action or justified stop |
| **Total** | **30** | | |

Prefer test-based oracles and seeded defects over hand adjudication; human labeling time is the scarcest input.

For code review, include clean patches that **must be accepted** as well as defective ones to measure false rejection. If historical labels are dubious, adjudicate by tests or expert review before use. Controlled defect injection can add boundary, compatibility, authorization, concurrency, or migration failures, but record these as **synthetic variants** and verify that the defect is realistic.

**Context stress protocol:** for selected cases, test the same core question with 8K, 32K, 64K, and 128K+ input envelopes only where supported and actually relevant. Increase *legitimate* code/log/context, not meaningless padding. Put essential constraints at different positions, include stale or superseded information that the model must distinguish, and record truncation and effective evidence retrieval. Account for tokens needed for output and tool traces; never fill the entire advertised context indiscriminately.

## 9. Full epic qualification in Stage 1B

After Stage 1A screening, use **4–5 complete epic replays** per final candidate (ideally one or two), not every historical epic and not every candidate. Select at least: one routine control, one complex architecture task, one review/churn case, one high-context or tool-stress case, and one escalated/recovery case if using five.

**Package review:** if these epics form a real sequential dependency chain, evaluate them as one 4–5-epic integrated package. If they're unrelated, group for human inspection but do not score fictional integration. Batch human review must examine requirement coverage, outputs, defects, integration, usability, maintainability, and residual risk, not merely test pass count.

**Consistency:** for finalists, repeat selected high-risk epics from clean snapshots **three times each** using independently recorded trials. Do not turn three repeats of one epic into three independent unique-case observations. Expand to 8–12 unique epics only if the candidate is promising and within the approved budget.

**No mandatory frontier replay.** Existing vendor runs are optional explanatory data. If orchestration policies change, freeze the framework version for comparisons and rerun only affected sentinel cases before resuming selection; any final comparative claim must state the exact version being tested.

## 10. Cost, early stopping, and qualification discipline

Set budgets before runs: `max_usd_per_call`, `max_usd_per_role_challenge`, `max_usd_per_epic`, `max_usd_per_candidate`, `max_usd_per_stage`, plus token, turn, review-iteration, and wall-clock caps.

- Begin with small, cheap role challenges; advance only viable models.
- Stop a model on an agreed hard failure (e.g. security-critical behavior or incompatible tool protocol) and log the reason; do not silently drop failed cases from its denominator.
- A `budget_exhausted` result is **not the same as an incorrect answer**; report separately and count against operational viability.
- Use actual provider input/output rates and logged tokens; include prompt duplication, tool messages, retries, model load if self-hosted, and human verification time.
- If a case requires excessive tokens relative to diagnostic value, test its isolated defect or its context mechanism before any full replay.
- Never tune or select a model using sealed holdouts. New model revisions, fine-tunes, or changed task prompts require requalification or a new manifest version.

## 11. Required evidence and selection report

The Stage 0 selector must produce:

1. **Inventory CSV/Parquet** of all historical epics and fields with missingness and replayability flags.
2. **Stress dimension matrix** (D1–D12), raw measures, thresholds, and reason codes for scores.
3. **Root-cause catalog** separating intrinsic model problems from review, orchestration, context, and environment problems.
4. **Selected 8–12 epic manifest** including primary slot, secondary stress labels, split, start commit, oracle, and estimated replay budget.
5. **Excluded/backup cases** with exclusion reasons and potential repairs.
6. **20–30 challenge manifests** with independently adjudicated expected results and no answer leakage.
7. **Coverage report:** stress dimensions, compound interactions, repo/language diversity, missing strata, and production-distribution mismatch.
8. **Cost forecast:** expected and pessimistic API costs, token burden, replay duration, stop rules, and human QA effort.
9. **Risk register:** weak acceptance oracles, non-reproducible dependencies, sensitive data, flakiness, or unavailable commits.

## 12. Illustrative epic manifest

```yaml
cohort_version: epic-cohort-v1
case_id: EPIC-042
case_family: project-A-refactor-series
primary_slot: review_churn
stress_labels:
  - repeated_rejection
  - long_context
  - cross_module
scores: {D1: 4, D2: 4, D3: 3, D4: 5, D5: 5, D6: 3, D7: 4,
         D8: 4, D9: 4, D10: 3, D11: 4, D12: null}
raw_features:
  review_rejections: 4
  distinct_defect_count: 2
  maximum_observed_prompt_tokens: 64000
  required_context_tokens: null  # to be investigated; not inferred from observed prompt
root_cause_hypotheses: [review_quality, context_management]
replayability: A
start_repo_sha: <git-sha>
oracle: {id: acceptance-042, version: v1, independent: true}
sensitive_data_review: cleared
split: model_selection
estimated_tokens: {input: 0, output: 0, confidence: low}
cost_caps: {per_challenge_usd: null, per_epic_usd: null}
future_solution_leakage_check: passed
```

This example is a **schema illustration**, not an actual identified historical epic or observed measurement.

## 13. Gate 0 → 1 readiness checklist

- [ ] Historical inventory searched without silently excluding failed or missing runs.
- [ ] Selected epic IDs and Git start commits can be reproduced.
- [ ] At least 8–12 candidate epics or an explicitly documented smaller pool and evidence gaps.
- [ ] Routine, coding, review, remediation, escalation, context, and tool-stress coverage documented.
- [ ] Correct and defective review artifacts independently labeled.
- [ ] Sensitive material removed or approved for the selected provider.
- [ ] Challenge inputs cannot reveal future solutions or reviewer conclusions.
- [ ] Held-out cases sealed at the case-family level.
- [ ] Full replay and isolated challenge cost forecasts available.
- [ ] Quality thresholds, budget caps, retry policy, and early stopping signed off.
- [ ] Framework version and evaluation harness reproducibly pinned.

**Exit artifact:** versioned, auditable cohort manifest, challenge manifests, coverage/cost report, and explicit caveats. Proceed to Stage 1A **without having to replay any frontier-model epics**.
