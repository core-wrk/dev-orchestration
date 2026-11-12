# EPIC: Historical Churn Analysis and Qwen 4B/9B Experiment Plan

> **Superseded (2026-11-11).** Earlier, narrower project (Qwen 4B/9B on the Intel MacBook Pro, two roles). The current goal and gates are in [`stage-gates.md`](./stage-gates.md) and [`epic-selection.md`](./epic-selection.md). Kept for its churn taxonomy and historical context.

**Status:** Research and evaluation plan; not an authorization for live role replacement  
**Last updated:** 2026-11-06  
**Companion / governing strategy:** `EPIC_LOCAL_LLM_SPECIALIZATION_STRATEGY.md`  
**Air-side workspace:** existing `dev-orchestration` checkout, plus approved read-only access to relevant historical repositories  
**Pro-side workspace:** dedicated `local-llm-lab` (or equivalent private lab), with model weights and logs kept out of Git

## 1. Research goal

Determine whether **Qwen3.5-4B** and **Qwen3.5-9B**, operating in EPIC's **implementer** and **implementation-reviewer** roles, can increase **independently accepted, unattended development throughput** while reducing avoidable review/repair churn, escalation, goal reopening, and consumption of capped frontier-model usage.

Do not optimize solely for prompt tokens, tokens/second, one review score, provider dollar equivalent, or the fraction of roles assigned locally. Multi-hour/multi-day jobs are acceptable if they **converge**, stay safe, survive interruption, and do not occupy the MacBook Air. An unbounded local loop that never produces an accepted deliverable is not success.

**Research propositions to test:**

- **H1 — Local feasibility:** Both 4B and 9B can execute a meaningful subset of EPIC reviewer contracts with reproducible, schema-valid outputs.
- **H2 — Implementer feasibility:** At least one candidate can perform restricted, tool-capable code changes in an isolated worktree, pass deterministic checks, and respect scope boundaries.
- **H3 — Churn reduction:** The best local implementer/reviewer combination reduces *avoidable* rework and increases accepted goal-family completion versus comparable existing EPIC behavior.
- **H4 — Role-specific improvement:** EPIC-specific prompts/context/structured contracts improve results over general instructions with unchanged weights; permitted parameter/weight adaptation is justified only if residual systematic failures persist.
- **H5 — Autonomous operations:** A Pro-owned queue can continue, recover, and report progress without depending on the Air or silently consuming frontier subscriptions.

Each hypothesis may be disproved. Record negative findings, counterexamples, and unknowns.

## 2. Available evidence and its limitations

Historical Air audit (as of Nov 5, 2026):

- **338** saved run IDs in **7** repositories, covering Sep 1–Nov 5.
- Terminal snapshots: **41 COMPLETE_LOCAL**, **187 FAILED**, **94 ESCALATED**, **8 CANCELLED**, **6 BLOCKED**, **2 PAUSED_USAGE**.
- **1.227 billion** normalized token events in the available records (partial and cache-heavy). Implementation worker **53.02%**, implementation reviewer **26.84%**.
- **399** saved plan-review versions, including **277 CHANGES_REQUIRED**; **170** implementation-review versions, including **60 CHANGES_REQUIRED**. These are review artifacts, not independent judgments.
- **159** `plan_reconciled`, **62** `validation_repaired`, and **42** `remediated` events; the counts are events, not unique tasks or verified successful repairs.
- **88** runs have a mechanical minimum evidence bundle (criteria, validation, final verification, patch). Their actual replay suitability and independent labels are unverified.
- The audited EPIC role adapter registry supports Codex and Claude CLIs, not an already-verified local endpoint. The existing Codex invocation ignores user config and does not pass `--oss`/`--local-provider`.

**Critical cautions:** Do not equate `FAILED` or `ESCALATED` with model-caused failure. Do not equate `COMPLETE_LOCAL` with independently accepted or deployed work. Do not treat a frontier reviewer verdict as the correct answer. Do not treat a run's summed tokens as a single context window or its reported cost as cash spent. Historical model bindings, source revisions and failure modes may differ from today's code.

## 3. Workstream A (MacBook Air): Build a goal-family churn ledger

### 3.1 Define the unit of analysis

A **run** is an EPIC execution record. A **goal family** is the original development objective and **all linked attempts to accomplish it**, including restarts, reopens, retried goals, successive runs, remediation iterations, and near-duplicate task submissions.

Prefer explicit references/IDs. When they are missing, link runs only using corroborating evidence such as original request/goal hash, repo/branch/base commit, issue reference, plan ancestry, artifact references, stable worktree IDs, close timestamps and substantial task equivalence. Assign a **link confidence** and allow `unlinked/unknown`; do not silently merge unrelated work. Track goal families that cross EPIC run IDs or repositories.

The 338 run IDs are a starting point, **not a denominator for autonomous goal completion** until linked into families and classified by eligibility.

### 3.2 Reconstruct the timeline of high-churn families

For each candidate family, reconstruct the stage sequence and meaningful state transitions:

```text
Goal submitted
 -> classified / planned / reviewed / reconciled
 -> approved (if required)
 -> implemented -> validated -> reviewed
 -> remediation -> revalidation -> re-review [repeat]
 -> verified / COMPLETE_LOCAL / FAILED / ESCALATED / BLOCKED
 -> if reopened: new run, repeated stages, human rescue, eventual outcome
```

Capture start/end timestamps from actual event metadata (do not use date-like run IDs as confirmed clocks), role/model actually invoked when available, artifact hashes, diff and acceptance-criteria versions, review findings with stable IDs, validation commands/results, process errors, usage-limit pauses, manual actions, and what was preserved/lost at restart.

Explicitly distinguish:

- **Useful remediation:** a valid defect was caught, corrected, and verified.
- **Avoidable churn:** repeated or contradicted findings, incorrect/out-of-scope review requests, regression on previously fixed criteria, retrying without new evidence, loss of context after reopening, or preventable orchestration/tool failure.
- **Unavoidable human decision:** legitimate policy gate, unresolved product ambiguity, security decision, or scope expansion requiring authority.
- **Unknown:** evidence does not support attribution.

A repair loop is not automatically waste; the same safety gate may have prevented a bad deliverable.

### 3.3 Root-cause taxonomy

Apply one **primary proximate cause**, optional contributing causes, stage of first manifestation, and confidence with supporting artifact references:

| Code | Failure/churn class | Examples and diagnostic evidence |
|---|---|---|
| `GOAL_AMBIGUITY` | Requirement or plan unclear/inconsistent | Repeated interpretations, missing acceptance criterion, contradictory instructions |
| `IMPLEMENTATION_DEFECT` | In-scope code is incorrect/incomplete | Reproducible test failure, independently confirmed missing behavior, regression |
| `IMPLEMENTER_TOOL_FAILURE` | Agent failed to use tools/repo correctly | Invalid tool calls, failed shell commands, wrong file/worktree, context search failure |
| `REVIEW_VALID_FINDING` | Reviewer caught a real defect | Grounded blocking finding later independently confirmed |
| `REVIEW_FALSE_POSITIVE` | Reviewer demanded an unsupported change | Finding cannot be reproduced, contradicts approved scope or evidence |
| `REVIEW_MISSED_DEFECT` | Reviewer passed or omitted a real defect | Independent test or later review demonstrates missed mandatory failure |
| `REVIEW_IMPLEMENTER_PINGPONG` | Repeating disagreements or reversible changes | Similar findings recur across cycles; fixes are reintroduced or undone |
| `SCHEMA_CONTEXT_FAILURE` | Structured output, truncation or missing evidence | Invalid JSON, oversized packet, essential context excluded, lost state |
| `FRAMEWORK_STATE_FAILURE` | Orchestration state/recovery defect | Incorrect checkpoint, stale worktree, duplicated work, broken resume/escalation |
| `ENV_DEPENDENCY_FAILURE` | Non-model external/local condition | CI dependency failure, missing compiler, file permissions, test flakiness |
| `LIMIT_TIMEOUT` | Provider quota, timeouts or interrupted process | Distinguish capped frontier calls from task deadline and actual stall |
| `POLICY_APPROVAL` | Required human approval or protected boundary | Legitimate approval/authorization; not a quality-model error |
| `EXTERNAL_OTHER` | External blocker or other documented cause | Known external service issue or project dependency |
| `UNKNOWN` | Insufficient evidence | Incomplete records; cannot fairly attribute |

Multiple causes can co-occur. Separate a **root cause** from a **terminal state**: e.g., a run may end `ESCALATED` because a remediation cycle limit was reached, while the underlying problem was an ambiguous requirement or a reviewer false positive.

### 3.4 Churn metrics by goal family

Report each dimension separately before creating any composite ranking:

- Number of run IDs and reopen/restart events.
- Plan versions, reviews and reconciliations.
- Implementation attempts, patch reversals, validation failures and repair cycles.
- Implementation-review versions, blocking findings, repeated IDs and overturned/unsupported findings.
- Consecutive cycles without objective improvement (same failing test, same criteria, same unresolved blocker).
- Number and reason for terminal escalations/failures; ultimate independently accepted outcome, if known.
- Total elapsed clock time across attempts, active worker time when available, inactive delay, and human intervention count/active minutes when observed.
- Provider calls and normalized token usage across all linked runs (including repeated cached input; mark missing records), plus separately labeled actual/subscription-cost evidence if available.

Create **two rankings**, not just one: (a) highest **observed churn burden** and (b) highest **plausibly preventable churn burden** with high attribution confidence. Do not score unknown human-time or missing token data as zero. Normalize by goal size/tier or present matched groups; large difficult goals naturally have more iterations.

### 3.5 Case studies: deeply analyze the worst loops

Select approximately **10–15 high-churn goal families** from the upper tail of observed burden across different projects/tiers, plus **5–10 lower-churn matched controls** (similar task class/complexity) where evidence permits. Include both failures and successes. This is a qualitative diagnostic sample, not an unbiased population estimator.

For each case produce a short, evidence-based vignette:

```yaml
family_id: <stable anonymized id>
project: <non-sensitive project label>
original_goal: <redacted high-level outcome>
classification_and_scope: <tier / constraints>
run_ids: [<linked ids>]
observed_result: <accepted | incomplete | failed | escalated | unknown>
chronology: <stage-by-stage fact sequence>
first_divergence: <earliest verified point of non-convergence>
review_findings: <valid | invalid | unknown, with evidence>
remediation_effect: <test/criterion changed? or no improvement?>
restarts_and_context_loss: <facts / unknowns>
primary_cause: <taxonomy code, confidence>
contributing_causes: [<codes>]
manual_rescue: <what action, when, evidence or unknown>
local_model_opportunity: <implementer | reviewer | both | neither>
counterfactual_hypothesis: <specific change that might avert churn>
independent_evaluation_oracle: <test, source fact, adjudication>
fixture_eligibility: <yes | no | needs reconstruction>
security_and_training_rights: <allowed for eval? allowed for adaptation?>
```

Do not fill gaps with narratives inferred from saved model opinions.

## 4. Workstream B (Air): Produce reproducible, independent benchmarks

### 4.1 Two benchmark tracks

**Track R — Implementation-review replay (first):** Frozen approved plan, acceptance criteria, diff, deterministic validation and permitted relevant code excerpts. Compare local reviews against **independently confirmed** defects and unnecessary review findings. Start with bounded packets, then agentic repo review where supported.

**Track I — Implementer replay:** Frozen starting commit, approved goal, permitted repo/sandbox, dependencies, tool policy and deterministic acceptance checks. The model must generate changes in a disposable worktree and produce evidence; output-only code snippets are not considered implementer success. Review resulting patches independently and record scope/security defects.

**Track E — End-to-end loop (later):** Execute implementer + reviewer + remediation + validator under the **same EPIC stage contracts, fixed loop limits and safety rules**; measure whether the whole goal family reaches an independently acceptable local deliverable without manual rescue. This is the deciding test for the north-star objective.

### 4.2 Eligibility, leakage and labels

- Use only appropriately authorized, non-sensitive cases. Never export PHI, private credentials, unrestricted client code or raw sensitive agent transcripts to the Pro.
- Require frozen task input/base commit/allowed tools and reproducible or clearly qualified outcome evidence.
- Group linked runs, reopened goals, near-duplicate diffs, closely related issues and shared solution families **before** partitioning. Split by family into development and a **sealed final holdout**; avoid learning from future repairs of the same underlying defect.
- Historical Opus/Luna/Sol outputs are **comparators, not gold labels or automatically permitted fine-tuning targets**.
- Adjudicate defects via deterministic tests, seeded defects in disposable repos, source-supported evidence and/or blinded human examination. Use `unknown` rather than forcing unsupported labels.
- Never use holdout cases to write prompts, decide examples, choose model checkpoints, edit weights or set thresholds. If examples are limited, report the resulting uncertainty.

### 4.3 Initial dataset construction

From the 88 mechanical minimum bundles, establish the true number of replayable non-sensitive cases. Aim initially for **10–20 review fixtures** plus targeted high-churn diagnostic cases and matched stable controls. Expand to implementer fixtures as base commits/dependencies become reproducible. A 30–50-case per-stratum exploratory comparison is a later ambition, not a claim that sufficient data already exists.

For difficult churn episodes that cannot be safely replayed, create **synthetic analogues** capturing the specific defect mechanism, labeled clearly as synthetic and never presented as original historical cases.

## 5. Workstream C (MacBook Pro): Test Qwen 4B and 9B

### 5.1 Runtime and hardware constraints

Audited host: 2019-era Intel 16-inch MacBook Pro (`MacBookPro16,1`), Core i7-9750H 6C/12T, 32 GB RAM, Radeon Pro 5300M 4 GB. Use an explicitly pinned compatible llama.cpp/`llama-server` build and appropriately licensed quantized Qwen3.5-4B and Qwen3.5-9B GGUF revisions; compare CPU inference with verified Metal offload if functional. Ollama CPU-only can be an operational comparator.

The earlier handoff also contemplated a 0.8B **smoke-test** model, which is useful only to verify runtime/protocol plumbing. It is **not** one of the two primary quality candidates in this research.

Run one model/job at a time initially; load/switch models as needed. Start with the context a case actually requires rather than silently truncating it to 4K/8K. If a task does not fit safely, record **context-ineligible** rather than grading the model for missing evidence. Record actual memory/swap, crashes, long stalls, model/server restarts and total wall clock. **Slow completion is acceptable; non-convergence, uncontrolled retries and lost state are not.**

### 5.2 Controlled experimental conditions

Keep model, role, input, frozen repo state, permissions, test budget, schema and scoring rule explicit. Change only one major dimension at a time for attribution.

| Condition | Implementer | Implementation reviewer | Main question |
|---|---|---|---|
| `HIST` | Historical observed provider | Historical observed provider | Reference trace only; **not** a controlled replay or gold outcome |
| `R4_BASE` | Historical saved patch | Qwen 4B, base role prompt | Can 4B detect defects without unnecessary churn? |
| `R9_BASE` | Historical saved patch | Qwen 9B, same contract | Does 9B improve reviewer quality materially? |
| `R4_SPEC` | Historical saved patch | Qwen 4B, EPIC-specialized prompt/context | Does role specialization improve 4B without changing weights? |
| `R9_SPEC` | Historical saved patch | Qwen 9B, EPIC-specialized prompt/context | Does specialization improve 9B? |
| `I4` | Qwen 4B agentic | Independent tests and fixed review policy | Can 4B implement bounded goals safely? |
| `I9` | Qwen 9B agentic | Independent tests and fixed review policy | Can 9B implement bounded goals safely? |
| `E4_9` | Qwen 4B | Qwen 9B | Does asymmetric specialization help convergence? |
| `E9_4` | Qwen 9B | Qwen 4B | Is the reverse allocation better? |
| `E4_4` / `E9_9` | Same-sized model | Same-sized model | How do homogeneous local teams compare? |

Do **not** launch the entire matrix on all cases initially. Stage reviewer tests, then implementer tests, then a small end-to-end joint pilot on cases where both roles meet minimum safety/quality gates. Use the same fixed maximum remediation cycles as the appropriate EPIC tier unless a separately approved study explicitly varies the loop policy. Preserve independent deterministic validation.

### 5.3 First technical acceptance checks

A model/run must demonstrably:

- Produce schema-valid structured artifacts with stable finding/criterion identifiers and usable evidence references.
- Fail clearly if essential context is missing, rather than issue confident unsupported `PASS`/`CHANGES_REQUIRED` judgments.
- Avoid unapproved filesystem/network/scope changes and honor protected boundaries.
- For implementer trials, work in isolated, disposable Git worktrees, use permitted tools, preserve changes and run expected checks.
- Terminate or checkpoint predictably and preserve a durable error trace when interrupted.
- Make **zero unapproved Anthropic/OpenAI/Gemini fallback calls**. Record actual calls, not just intended settings.

Failure of these checks is a blocker for live EPIC substitution even if some example outputs look good.

## 6. How to score improvement

### 6.1 Per-role measures

**Implementer:** independently accepted patch rate; mandatory acceptance-criterion pass; first-pass test success; unplanned scope edits; test regressions; tool failures; correct escalation/abstention; repair cycles; reproducibility at a frozen base commit.

**Reviewer:** confirmed blocking-defect recall and precision (only over independently labeled findings); invalid blocking findings per review; evidence grounding; missed severe defects; useful actionability; repeated false-positive/duplicate findings; structured-output validity; correct abstention on insufficient context.

**Do not use reviewer agreement with Opus as the primary metric.** Two reviewers can agree and be wrong, and an independent local reviewer can legitimately disagree with Opus.

### 6.2 Whole-goal measures (decision-making metrics)

| Primary / guardrail | Numerator / denominator or method |
|---|---|
| **Autonomous acceptance rate** | Independently accepted families with no unplanned human rescue / all eligible, attempted families; report sample size and task mix |
| **Accepted throughput** | Independently accepted families per elapsed calendar week for one worker; report queue backlog and case difficulty |
| **Escalation and restart incidence** | Families with avoidable escalations/reopens / eligible families, grouped by confirmed root cause |
| **Review/remediation churn** | Mean/median review iterations and remediation attempts per accepted family; also report failures rather than censoring them |
| **Human rescue burden** | Intervention events and verified active minutes per accepted family; missing effort recorded as unknown |
| **Frontier-quota reliance** | Count actual external invocations and separately reported provider token categories by family/role; express no-capped-call pilot compliance as a count |
| **End-to-end elapsed time** | Submission to independently accepted deliverable or terminal noncompletion, across all linked attempts; show queue delays and uncertainty |
| **Critical regressions** | Severe missed defects, safety/policy violations, false approvals, data leaks, tool permission violations, unrecoverable state |

Avoid distorted success rates: do not drop stalled/failed cases, exclude unknown outcomes without reporting exclusions, count restarts as separate successes, or treat deliberate policy escalations as avoidable model failures. Match case classes and include uncertainty intervals for comparisons when sample size permits.

### 6.3 Review-loop convergence signals

For every remediation iteration, record:

```text
iteration_id
patch_hash_before / patch_hash_after
validation_failures_before / after
blocking_findings_before / after (with stable IDs and evidence)
criteria_satisfied_before / after
new_regressions
changed_scope
reviewer_model + prompt_revision
implementer_model + prompt_revision
human_intervention / frontier_call (if any)
```

Classify each loop as **converging**, **neutral**, **regressing**, or **undetermined** based on independent changes in criteria/tests/confirmed findings—not merely reviewer sentiment. This is the most direct way to find expensive reviewer-implementer ping-pong.

## 7. Diagnose historical high-churn cases before fine-tuning

Run an explicit **failure-to-intervention mapping**:

| Observed recurring problem | First test / system response | Would weight adaptation be justified? |
|---|---|---|
| Missing approved acceptance criteria | Repair input/plan/contract; improve validation | Not primarily a weight problem |
| Invalid output format or missing finding IDs | Schema/constrained decoding, prompt and contract tests | Only if persistent after simpler controls |
| Implementer changes wrong files / unsafe scope | Tool policy, sandboxing, exact goal/context, tests | Model adaptation cannot replace permission controls |
| Reviewer invents blockers or repeats already resolved findings | Evidence citations, deduplication, stable finding IDs; 4B vs 9B prompt evaluation | Possibly, with confirmed labeled training data |
| Reviewer misses actual bugs | Improve context/tools, stronger independent tests and role capability | Possibly; must guard against higher false-positive churn |
| Remediation loop oscillates | Persist issue state, changed diff, exact acceptance checks; choose role pairing and convergence rule | Potentially, if model-specific and reproducible |
| Context lost at restart | Better checkpoint/resume and job-family state | Not a model-weights problem |
| Provider usage cap / timeout | Local execution, durable retry/recovery, explicit quota policy | No weight adaptation needed |
| Genuine ambiguous product/security decision | Request authorized human input and preserve context | Do not train the model to bypass approval |

**Rule:** Weight specialization is justified only for an identifiable recurring model behavior, after confirming the input/context, tool interface, prompt/schema and workflow conditions are not the dominant cause. Treat Weight-Space Programming as exploratory, not an established route to expert coding ability.

## 8. Capacity, quota and cost discipline

The primary scarcity is **capped frontier subscription access** and **human attention**, not CPU time on the Pro. Accordingly:

- A slow local run is economically useful if it finishes correctly, does not occupy the Air, avoids a subscription-capped provider call, and does not trigger costly rework.
- Measure **avoidable frontier invocations** and **frontier invocations per independently accepted family**; do not claim subscription quota conversion from the historical 1.227B tokens without account-specific allowance data.
- Keep review and remediation bounded, with clear evidence-based stopping/escalation. Local tokens are cheap in vendor-quota terms, but endless loops waste queue capacity and obscure defects.
- Log energy, machine runtime and other cash cost as diagnostics. Separately label actual billed API cost, provider-estimated amounts and hypothetical usage equivalents.
- Compare **capacity per week** and **human rescue minutes per accepted deliverable**, not only token price or speed of an individual reviewer.

## 9. Work allocation and exchange protocol

| MacBook Air — authoritative evidence/control | MacBook Pro — experimental execution/worker |
|---|---|
| Inspect current EPIC source, historical runs, goal-family relationships and review artifacts | Confirm runtime, toolchain, tailnet/SSH and Qwen 4B/9B weights/build versions |
| Diagnose churn, independently adjudicate defect examples, design tests and holdout | Run bounded Qwen reviewer replays and sandboxed implementer trials |
| Prepare sanitized, versioned fixture bundles and score returned results | Maintain durable result envelopes, run logs, resource traces, error/cancellation records |
| Compare cases, publish root-cause summaries and decision report | Eventually maintain worker queue, checkpoints and private status interface (separate approval) |
| Remain responsive for normal work | Continue long jobs when Air disconnects; no automatic frontier fallback |

Exchange a versioned `epic-local-experiment-bundle-v1` of approved fixtures using authenticated SSH/SCP over Tailscale (or a reviewed private repo), with manifest, hashes, model/role contract, cases, output schemas, scorer specification, and data rights. **Do not export sealed holdout labels into prompt tuning or weight development.** No public API endpoints or automatic pushes.

Minimum result fields: `experiment_id`, `case_id`, `family_id`, `role`, `model_id`, `model_revision`, `quantization`, `prompt_version`, `runtime_version`, `mode`, `base_commit`, `input_hash`, `status`, `outputs`, `test_results`, `validation_outcomes`, `findings`, `errors`, `start/end_time`, `stage/iteration`, `provider_calls`, `resources`, `checkpoint`, `artifact_hashes`, and `adjudication_status` (on Air). Use append-only events for long-running job progress. Protect content and secrets in logs.

**Operational safety:** One queued active inference/agent job initially. Long configurable deadlines and progress heartbeats; bounded retries and explicit interruption recovery. No unapproved remote control, auto-merge, deployment, security-setting changes, PHI transfer, or new paid API calls. Existing role defaults remain unchanged until a separate implementation gate is passed.

## 10. Practical phased execution checklist

### Milestone 1 — Explain historical churn

- [ ] Recompute run inventory and link runs into goal families with explicit confidence.
- [ ] Identify highest-churn and likely avoidable-churn families; include cross-run reopenings/restarts.
- [ ] Reconstruct 10–15 deep-dive failures/churn loops and 5–10 matched controls, with root causes and independent evidence.
- [ ] Report which **problems Qwen could plausibly solve**, and which instead need orchestration/tool/context changes.
- [ ] Define baseline whole-workflow KPIs with denominators, exclusions, missingness and uncertainty.

**Artifact:** `EPIC_CHURN_ROOT_CAUSE_REPORT.md` plus an appropriately protected family ledger and anonymized case index.

### Milestone 2 — Test reviewers with unchanged weights

- [ ] Validate Qwen3.5-4B and Qwen3.5-9B compatibility and actual supported context on Pro.
- [ ] Replay 10–20 independently qualified safe review cases (and representative churn cases where available).
- [ ] Compare generic vs EPIC-specific prompts with fixed output schema, capped inputs, explicit missing-context handling.
- [ ] Score real blocker recall, false-positive churn, evidence quality and schema compliance—do not score by agreement with Opus.
- [ ] Record resource stability, iteration time, and model/server recovery for long jobs.

**Artifact:** `QWEN_4B_9B_IMPLEMENTATION_REVIEW_BENCHMARK.md` with per-case outputs and score evidence.

### Milestone 3 — Test implementers with tool access

- [ ] Verify an actual compatible agent harness, sandbox, Git worktrees and tool calling; no direct EPIC default switch.
- [ ] Replay bounded implementation cases at frozen commits, first individually with 4B then 9B.
- [ ] Run independent deterministic checks and compare regressions, scope violations, repeat repairs and accepted patch quality.
- [ ] Record where the model's failure is attributable to context, tools, reasoning, format or environment.

**Artifact:** `QWEN_4B_9B_IMPLEMENTATION_BENCHMARK.md` with patch references, test evidence and failure analysis.

### Milestone 4 — Reproduce and reduce the actual churn loop

- [ ] Choose a **small, diverse** subset of high-churn families with safe, reproducible starting states and independent validation.
- [ ] Replay fixed EPIC loops for `E4_9`, `E9_4` and only then `E4_4`/`E9_9` if informative.
- [ ] Preserve existing stage contracts, safety gates and remediation limits; measure convergence and accepted family completion.
- [ ] Evaluate failures and gains against matched simple-control families, so avoiding hard cases does not look like progress.
- [ ] Keep history-derived outputs as comparators only; do not automatically burn frontier tokens for new baselines.

**Artifact:** `EPIC_LOCAL_LOOP_CONVERGENCE_REPORT.md` with cause-specific results and a recommended pairing policy.

### Milestone 5 — Decide whether to specialize weights or integrate

- [ ] If prompt/config changes suffice, use them before training.
- [ ] If repeated role-specific defects persist, propose an authorized training corpus, license/provider-terms review and LoRA/weight-edit study with an untouched holdout.
- [ ] If end-to-end quality is acceptable, propose the **minimum opt-in EPIC local adapter change** and a rollback plan; do not change default production bindings without separate approval.
- [ ] Design/authorize a Pro-owned durable queue and private Air-based observability with checkpoints, intervention controls and clear failure modes.

**Artifact:** `EPIC_LOCAL_MODELS_PHASE_DECISION.md` stating evidence, tradeoffs, approval gates and next experiments.

## 11. Decision framework and stop conditions

After each milestone, classify every major hypothesis as **supported**, **unsupported**, or **not yet testable**, with sample size, eligible-case denominator, evidence, confidence, and limitations. Never call an inconclusive small sample “proof of parity.”

**Stop or restrict a candidate if** it makes unapproved provider calls, violates sandbox/data boundaries, cannot return correct role contracts, repeatedly misses independently verified critical blockers, causes uncontrollable remediation loops, cannot preserve recoverable state, or requires context it cannot safely process. A candidate may remain useful for simpler, lower-risk subtasks even if it fails as a full implementer/reviewer.

**Promote a local pairing only after** repeated independent case-level evidence shows correct outcomes, acceptable critical-defect control, and better or at least non-degraded *whole-workflow* convergence with reduced capped-frontier reliance and human rescue. Set explicit numerical pass thresholds after baseline case difficulty and adjudication are understood, not from the current high-level audit counts.

## 12. Instructions for future Codex agents

When using this plan, first read `EPIC_LOCAL_LLM_SPECIALIZATION_STRATEGY.md` and preserve its north-star definition and guardrails. Inspect the **current** repos, tools and artifact schemas; the Nov 5 findings are a dated snapshot, not a substitute for inspection. Work in isolated research branches/worktrees and dedicated Pro lab paths, keep historical records immutable, make benchmark scripts/test fixtures reproducible, and log precisely what changed. Do not silently start frontier calls or swap live role defaults.

**Most important question at every review:** Has the experiment shown that EPIC can reach an accepted development outcome with less avoidable churn, fewer capped-frontier calls, and less unexpected human attention? If not, explain what failed and what evidence would resolve it.
