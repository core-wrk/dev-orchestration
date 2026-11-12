# Dev-Orch Open-Weight Model Selection and Stage-Gate Protocol

**Version:** 2.0 (proposed)  
**Date:** 2026-11-09  
**Status:** Working protocol; numerical targets and budgets require approval  
**Companion:** [`epic-selection.md`](./epic-selection.md)

> **Supersedes the governing objective and gates in evaluation protocol v1.1.** Historical frontier-model performance is *not* the acceptance standard. Existing frontier runs provide cases, incident history, and optional diagnostic comparisons. The updated orchestration framework and candidate open-weight models must meet **absolute quality and operational requirements**.

## 1. Mission and decision hierarchy

Select and, where useful, specialize the smallest practical open-weight model(s) that enable Dev-Orch/EPIC to deliver **correct, complete, useful software reliably and consistently with as little human intervention as reasonably acceptable**. Preserve justified human escalation for uncertainty, high-consequence changes, or unavailable authority. Optimize cost only after quality gates are met.

**Priority order:**
1. **Correctness and safety:** independently validated behavior, no known unresolved release-blocking defects.
2. **Reliable autonomous completion:** bounded retry/review loops; no silent failure or false completion.
3. **Repeatability:** comparable outcomes on independent repeats and across task types.
4. **Utility and maintainability:** delivered work solves the actual need and integrates across epics.
5. **Resource and economic efficiency:** cost per *human-accepted* deliverable, context capacity, wall-clock time, and operational effort.

A model need not match, surpass, or reproduce previous frontier-model outcomes. A model that beats an old frontier result but fails current independent acceptance criteria **fails**. A model that passes absolute criteria can advance regardless of historical vendor scores.

## 2. Unit of evaluation and completion statuses

- **Case:** Frozen, reproducible task setup at an exact repository commit with inputs, constraints, tools, and independent acceptance oracle.
- **Role challenge:** Isolated implementation, review, remediation, debugging, or context-retention test drawn from a case.
- **Epic replay:** Full Dev-Orch execution of one epic from a clean starting snapshot, including tools, review loops, retries, and permitted escalation.
- **Batch:** Four or five *autonomously verified* completed epics, assessed together by a human for completeness, accuracy, cross-epic integration, maintainability, and utility. A package can fail even if each epic passed automated checks.
- **Candidate configuration:** Exact model checkpoint, revision, provider, quantization, runtime, model adapter/tool parser, context limit, prompts, sampling settings, and orchestration version. Changes to any material field create a new configuration ID.

**Status semantics:** `attempted` → `autonomously_verified` or `blocked/escalated/failed`; later `human_batch_accepted` or `rework_required`. Never call an automatically green epic *human-accepted* before batch review. Human stops for justified safety/authority reasons are recorded separately from needless human rescue, and must not be hidden within the success rate.

## 3. Experimental controls and data integrity

- Freeze an evaluation **framework commit**, prompt/gate configuration hash, tool versions, runtime environment, and acceptance criteria for each comparison cohort. Dev-Orch may continue evolving on another branch; material behavior changes start a new evaluation version.
- Replay against isolated repository worktrees or equivalent sandboxes at historical start commits. Provision dependencies deterministically. No access to downstream fixes, future reviewer conclusions, or final patches unless the challenge explicitly begins at that later historical checkpoint.
- Use independent tests and human-labeled review ground truth, not the candidate's self-assessment or the historical reviewer's decision alone.
- Partition by epic/project/patch family to prevent training and evaluation leakage. Keep holdout cases sealed until qualification.
- Record all attempts, including timeouts, context truncation, inconclusive outcomes, tool failures, and cost-cap exits. Do not discard difficult failures.
- Sanitize secrets, credentials, PHI/PII, proprietary code, and sensitive operational logs before uploading to managed APIs. Provider retention/training terms and outbound-data permissions require review.
- For model specialization, maintain separate **training**, **development**, **model-selection**, and **held-out qualification** materials. Do not train on sealed holdouts or their final patches.

## 4. Outcome metrics and proposed gates

Targets are **provisional research targets**, not production guarantees. Lock thresholds and scoring rules *before* inspecting final qualification results. For a very small epic cohort, report descriptive evidence and classify a pass as **provisional**, never statistically proven reliability.

| Metric | Definition / denominator | Suggested evaluation rule |
|---|---|---|
| **Correct completion** (primary) | Epics satisfying independently specified functional and nonfunctional criteria / all attempted supported epics | Every claimed completion independently verified; aim toward ≥95% over a sufficiently large representative series, not from 4–12 trials |
| **Autonomous completion** | Correctly verified epics with no unplanned human rescue / all attempted supported epics | Maximize; ≥90% aspirational initial operating target, revise based on risk and scope |
| **Critical defects** | Independently confirmed severity-1 / security-critical escapes in outputs marked verified | **Zero observed** in the evaluation; any finding blocks release until adjudicated and remediated. Zero observed ≠ zero underlying risk |
| **Repeatability** | Independent clean replays yielding acceptable output / repeated attempts for selected cases | Screen with 3 seeds/runs on hard cases; investigate any inconsistent case; ≥90% an aspirational longer-run target |
| **Review correctness** | Defect recall, precision, false rejection, severity calibration on adjudicated artifacts | Predefine minimum recall and maximum false rejections; critical missed defects are blocking |
| **Bounded recovery** | Exceeding retry/review limits, repeated unchanged defect, unproductive looping | No infinite/unbounded loops; controlled stop with interpretable failure reason |
| **Batch acceptance** | 4–5-epic packages accepted by human without material rework / reviewed packages | Aim ≥90% after sufficient batches; log per-epic and cross-epic issues |
| **Intervention** | Unplanned human rescue count and minutes / attempted and accepted epic | Minimize while retaining necessary risk-triggered stops |
| **Resource fitness** | p50/p95 latency, total time, input/output tokens, max context, peak RAM/VRAM, OOM rate | Defined for deployment and hardware decisions, **not a substitute for quality** |
| **Total cost** | Managed API/GPU/hardware amortization + retries + verification + human review / human-accepted epics | Minimize *after* quality and utility gates |

Maintain a separate **supported-task scope**: a system can be qualified for routine and moderate epics but not security-sensitive migrations or 128K+ contexts. Never present a narrow pass as universal reliability. Report per-stratum outcomes; do not allow routine successes to hide extreme-case failures.

## 5. Stages and gates at a glance

| Stage | Purpose | Main environment | Exit / decision |
|---|---|---|---|
| **0 — Historical inventory and benchmark design** | Select cases, establish objective oracles, estimate costs and resource stress | Offline logs, repositories | Frozen challenge catalog, replayable cases, cost envelope, protected holdouts |
| **0.5 — Open-weight runtime path** | Make Dev-Orch able to call an open-weight model in every role, with tools and schema-valid output | Managed open-weight API + Dev-Orch adapter change | One trivial epic runs end to end with every role on an open-weight model and zero frontier calls; adapter route chosen |
| **1A — Low-cost capability screen** | Eliminate weak candidate models on targeted challenges | Managed open-weight APIs, candidates within the size ceiling (§7) | Correctness/defect gates passed on planning, plan review, implementation, review, remediation, verification and context tasks |
| **1B — Full epic and consistency qualification** | Confirm promising model configurations can complete coherent autonomous work with **every role on open weights** | Managed APIs + frozen Dev-Orch (including the Stage 0.5 adapter) | Provisional autonomous/reliability gate; 4–5-epic batch independently verified and human-reviewed |
| **2 — Self-hosted resource and fidelity profiling** | Check quantization, memory, speed, long-context and serving reliability | Ephemeral GCP NVIDIA GPUs | Model still passes quality checks; measured resource envelope and bounded workload |
| **3 — Pre-purchase hardware selection** | Decide mini 64 GB vs Studio 128 GB vs remain hosted | Stage 1–2 evidence + published/independent Mac benchmarks | Evidence-based decision; no requirement to own either Mac |
| **4 — Post-purchase validation** | Validate *the selected machine only* | Purchased Apple Silicon device | Actual throughput, memory, context, reliability, cost within approved limits |
| **5 — Continuous operational qualification** | Monitor release/batch quality and drift | Running framework | Expand supported scope only with evidence; retrigger gate on meaningful changes |

## 6. Stage 0 — Historical inventory and benchmark preparation

**Input:** existing EPIC runs, prompts, tool logs, review records, escalation history, repository commits, and completion evidence.

**Required work:**
1. Enumerate all historical epics and reconstruct initial states; mark complete/partial/unreplayable.
2. Score coding complexity, review sophistication, churn, failures, escalation, context, tool use, and compound stress (see companion selection protocol).
3. Separate actual history length from genuinely necessary context; keep both metrics.
4. Select an **initial 8–12-epic curated pool** with low-cost extracted role challenges. Do **not** promise to rerun every epic on every model.
5. Construct 20–30 inexpensive role challenges from the pool, plus context variants where meaningful; create independent oracles. Identify 4–5 epics that can form a coherent batch for later human package review.
6. Reserve at least a small sealed held-out subset (e.g., 2–3 epics from different task families). If the dataset is too small to split sensibly, label qualification exploratory and collect new cases before strong claims.
7. Estimate input/output-token and tool execution costs from historical traces, establish per-call/per-case/per-model limits, and define stopping rules.

**Gate 0 → 1:** case manifests validate; snapshot and acceptance checks are reproducible; no known answer leakage; selected cases cover mandatory stress dimensions; approval of cost caps and quality thresholds. **No frontier-model replay required.**

## 6A. Stage 0.5 — Open-weight runtime path

**Why this stage exists:** Dev-Orch currently registers only the `codex` and `claude` adapters (`src/dev_orchestration/adapters/registry.py`), and tool execution is delegated to those vendor command-line agents. No Stage 1 test can run until an open-weight model can be called through Dev-Orch with working tool use and schema-valid structured output. This adapter change is part of the framework commit frozen for Stage 1B.

1. Spike: run one trivial epic with every role pointed at one managed open-weight model, trying the cheapest existing route first (an existing CLI pointed at a compatible endpoint) before building anything new.
2. Record per role: structured-output validity, tool-call success, sandbox/scope enforcement, usage capture, and any frontier call actually made.
3. Decide the adapter route (reuse an existing CLI via configuration, a new adapter around an open-weight-capable agent CLI, or an orchestrator-level tool loop) and implement it behind explicit per-role configuration. No live default changes.

**Gate 0.5 → 1A:** one trivial epic completes with every role on open weights, zero recorded frontier calls, schema-valid outputs, and scope checks still enforced; or a documented reason why a route is not viable.

## 7. Stage 1A — Managed-API capability screen

**Goal:** find models technically capable of **every** Dev-Orch role without paying for entire workflows.

1. Choose a bounded list of deployable open-weight checkpoints. Verify exact model identity, terms/license, tool-calling compatibility, context/output limits, data policy, and eventual self-host availability. **Size ceiling:** prefer candidates whose 4-bit weights plus working context fit the hardware options in §10 (roughly ≤ ~70B parameters for a 64 GB mini, ≤ ~120B for a 128 GB Studio, to be refined in Stage 2). A larger model may be screened as a diagnostic upper bound, but passing with it gives no path to local hardware.
2. Run the same task-level challenges per role and configuration across **all roles**: classifier, planner, plan reviewer, reconciler, implementer, implementation reviewer, remediation and final verifier. Different roles may use different models.
3. Evaluate **planning** and **plan review** against frozen goals with adjudicated plan defects; **final verification** against patches with known criterion outcomes; **implementation** against tests and correctness criteria; **review** on frozen correct and defective patches with adjudicated labels; **remediation** against previously failed changes; **context** with required facts at early, middle, and late prompt positions.
4. Capture malformed tool calls, invalid edits, missed constraints, hallucinated APIs, invalid rejection reasons, truncation, and runtime failures.
5. Use a **progressive funnel**: smoke tests → 20–30 pooled challenges for viable candidates → stronger final candidates. Stop early for disqualifying correctness issues or repeated clear failures, but retain failure evidence.
6. Preserve at least some challenges for screening model updates without leaking holdout answers. Do not retune prompts against final sealed cases.

**Gate 1A → 1B (provisional):** passes all hard safety/critical correctness checks, is competent in relevant role challenges, has a plausible path to complete epics, and remains within an approved testing budget. Do **not** require equality to the historical frontier-model benchmark or meaningful improvement over it.

## 8. Stage 1B — Autonomous epic and batch qualification

**Goal:** test integration of model + orchestration, not isolated model cleverness. **Every role runs on an open-weight model**; a frontier model in any role makes the run a diagnostic, not a qualification result.

**Recommended economical sequence:**
- Run **4–5 full epics** with each of the top one or two candidate configurations, preserving clean initial states and independent automated verification. The 4–5 can be structured as an integrated delivery package when historical dependencies permit.
- For difficult/inconsistent cases, run **three independent clean repetitions** *selectively*, not every case by default. Track different failure modes across repeats.
- If a candidate appears viable, expand toward **8–12 unique epics total**, including fresh held-out cases, only as budget allows. Initial results are screening/qualification evidence, not proof of a 90–95% long-run completion rate.
- Where a true multi-epic package is available, have a human assess the **combined 4–5 accepted-as-automated epics** for correctness, completeness, cross-epic behavior, usability, maintainability, and risk. If historical epics are unrelated, do **not** fabricate an integration package; review a batch for individual utility and label cross-epic integration **not applicable**.

**Escalation policy:** classify `necessary_stop` (e.g. missing authority / safety-sensitive ambiguity), `unnecessary_rescue`, `bounded_technical_failure`, and `unbounded_loop`. Necessary stops can be correct behavior, but do not count as autonomous completion. Never reward silent unsafe continuation.

**Gate 1B → 2:** every reported completion passes independent checks; no unresolved critical defect; review/recovery is bounded and traceable; no obvious systemic failures in supported strata; batch review yields acceptable utility or explicit actionable corrections; candidate passes predeclared provisional quality rules. Mark uncertain results **inconclusive**, not equivalent to a pass. Costs/performance can be weak at this stage, provided Stage 2 has a plausible optimization path.

## 9. Stage 2 — Ephemeral GCP self-hosting feasibility

**Goal:** determine whether a shortlisted checkpoint remains correct and usable when self-hosted and quantized, and capture its resource envelope.

- Serve one model at a time using an appropriate GPU runtime (e.g., vLLM when supported). Secure access; no public unauthenticated endpoints. Confirm model-specific quantization, tool parser, context, and runtime compatibility.
- Verify self-hosted configuration against the managed-API result; a change in checkpoint, quantization, parser, or prompting must be labeled, rechecked for correctness, and not treated as identical.
- Profile model load time, prefill speed, decode speed, latency, memory peaks, KV cache, context scaling, retries, parser errors, OOM events, and hours billed.
- Exercise 8K, 32K, 64K, 128K+ contexts **only where supported and relevant**; do not confuse advertised context with practical stable operation.
- Test representative long tool loops and at least one high-stress replay, using full costs including idle/setup, storage, and retry overhead. Stop the GPU when complete.

**Gate 2 → 3:** quality guardrails preserved; resource fit is understood; no unaddressed systemic operational failure; estimates of Mac memory needs are defensible. **NVIDIA token rates do not predict Apple Silicon rates.**

## 10. Stage 3 — Select hardware without owning both options

**Candidates, configured prices supplied by project owner:** Mac mini 64 GB / 20-core GPU **$2,999**; Mac Studio 128 GB **$5,099**; plus managed API and episodic GCP alternatives. Verify exact chip configurations, published bandwidth, prices, and lease/return terms before decision.

1. Model sequential loading (primarily **one model at a time**) and quantify weights + KV cache + runtime + OS + practical headroom.
2. Distinguish **inference** feasibility from **LoRA/QLoRA training** feasibility (additional activations, optimizer/gradient costs, framework support).
3. Review independent Apple Silicon benchmarks for matching models, quantizations, contexts, and runtimes, documenting extrapolation uncertainty.
4. Forecast conservative/base/optimistic wall-clock time and 36-month cost per human-accepted epic, including hardware, power, subscription/cloud fallback, human review, and maintenance.
5. Prefer the mini if required supported workloads fit in 64 GB with comfortable headroom and credible throughput; justify the $2,100 Studio premium only by required model/context capacity, performance, or useful future flexibility.
6. Defer hardware if neither local option has a credible advantage over managed inference / episodic cloud.

**Gate 3 → 4:** approve one purchase (or **defer**). Do **not** require direct tests of both Macs.

## 11. Stage 4 — Validate purchased hardware

Benchmark only the machine selected. Pin MLX/Metal/llama.cpp version and model configuration; measure stable sustained inference, context, peak unified-memory pressure, swap, task and batch outcomes, model load/changeover time, and actual local throughput. Evaluate fine-tuning independently if it contributed to the purchase decision. Compare against pre-purchase projected ranges; if inadequate, optimize, use selective cloud fallback, or reconsider deployment. Do not assume a particular return policy.

**Gate 4 → 5:** meets accepted quality gates and operational requirements, or is explicitly qualified for a narrower supported-task scope with fallback.

## 12. Stage 5 — Continuous evaluation and human batch review

- Every completed epic must carry an **independent automated verification record** and a clear status; risky irreversible changes can require immediate approval rather than waiting for batch review.
- After **4–5 autonomously verified epics**, assemble a human-review package: objective, traceability matrix, diffs/commits, acceptance evidence, risk/limitations, reproducible demo, cross-epic integration checks, operational notes, and decision log.
- Human disposition: `accepted`, `accepted_with_followups`, `material_rework_required`, or `rejected`. Material rework reopens tasks and is counted in true delivery cost.
- Monitor rolling autonomous completion, human-rescue incidence, review false positives/misses, rework hours, cost per accepted epic, and quality drift by stress stratum.
- New model revision, material prompt policy, context policy, review gate, or tool adapter change triggers risk-based requalification; preserve historical comparability through explicit versions.

## 13. Cost controls and decision economics

Cost accounting must be based on **all attempted work**, not just successful runs.

`Total cost = managed API tokens + self-hosted compute + storage + model warmup + tooling + retries + escalations + infrastructure + human QA/rework`

`Cost per human-accepted epic = total attributable cost / human-accepted epics`

Before execution, assign `max_usd_per_call`, `max_usd_per_case`, `max_usd_per_model`, `max_usd_per_stage`, `max_tokens`, `max_retries`, and `max_wall_seconds`. Hard cap exhaustion is `budget_exhausted` (not an automatic quality failure); include it in feasibility analyses, and never omit it from the execution ledger. Have the harness stop evaluations that are clearly dominated, while avoiding premature rejection from one noisy trial.

## 14. Example machine-readable run record

```yaml
schema_version: 2
experiment_id: exp-2026-001
cohort_version: epic-cohort-v1
case_id: epic-042-remediation-02
case_family: epic-042
split: model_selection   # dev | model_selection | holdout
framework_git_sha: <sha>
prompt_policy_hash: <hash>
repository_start_sha: <sha>
model:
  checkpoint: <exact-id>
  revision: <revision>
  serving_provider: <managed-api-or-selfhost>
  quantization: <format-or-none>
  runtime: <runtime-version>
  adapter: <adapter-and-tool-parser-version>
  context_limit: 32768
  sampling: {temperature: 0, seed: null}
execution:
  role: implementer
  trial: 1
  result: autonomously_verified  # failed | blocked | necessary_stop | budget_exhausted
  review_rounds: 2
  escalation_reason: null
  tool_calls: 38
  input_tokens: 0
  output_tokens: 0
  peak_context_tokens: 0
  wall_seconds: 0
  cost_usd: 0
verification:
  oracle_version: v1
  acceptance_pass: true
  critical_defects: 0
  evidence_refs: []
batch_review:
  batch_id: null
  human_disposition: pending
```

## 15. Required deliverables and unresolved decisions

**Artifacts:** cohort manifest, role-challenge set and ground-truth labels, replay harness, evaluation ledger, candidate scorecards, human batch-review packages, GCP profiling reports, hardware decision memo, and post-purchase validation report.

**Decisions to lock before qualification:** supported epic classes and risk tiers; correctness oracle coverage; target intervention policy; per-role review precision/recall gates; hard failure classes; allowed human-stop conditions; screening and qualification budgets; repetition rules; context tiers; minimum throughput; and when evidence becomes sufficient to broaden deployment. Avoid implying that 4–12 epics alone establish a 95% completion rate.

**Companion selection procedure:** [`epic-selection.md`](./epic-selection.md).
