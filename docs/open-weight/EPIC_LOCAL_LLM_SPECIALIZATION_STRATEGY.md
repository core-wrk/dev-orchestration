# EPIC: Local LLM Specialization and Autonomous Delivery Strategy

> **Superseded (2026-11-11).** Earlier, narrower project (Qwen 4B/9B on the Intel MacBook Pro, two roles). The current goal and gates are in [`stage-gates.md`](./stage-gates.md) and [`epic-selection.md`](./epic-selection.md). Kept for its churn taxonomy and historical context.

**Status:** Working strategy / research charter — not an authorization to change production behavior  
**Last updated:** 2026-11-06  
**Owner:** Core Wrk  
**Primary system:** `dev-orchestration` (EPIC execution framework)  
**Companion document:** `EPIC_CHURN_ANALYSIS_AND_QWEN_EXPERIMENT_PLAN.md`  
**Earlier execution handoffs:** `EPIC_MACBOOK_AIR_EXPERIMENT_HANDOFF.md` and `EPIC_MACBOOK_PRO_EXPERIMENT_HANDOFF.md`

## 1. North star

Build an **autonomous, dependable, high-capacity software development orchestration system** that converts a queue of well-scoped EPIC goals into independently verifiable, reviewable deliverables with **minimal unplanned human intervention** and **minimal consumption of capped Anthropic/Claude and OpenAI/ChatGPT model usage**.

Use specialized open-weight models running locally on an always-on Intel MacBook Pro wherever they are demonstrably capable. Preserve frontier models for specifically authorized hard cases, research, and escalations—not as an invisible default fallback. Local execution may take hours or longer; **inference latency is not the primary optimization target**. The user must be able to continue working uninterrupted on a MacBook Air.

The purpose is **not** merely to replace individual model calls, maximize local token throughput, produce proprietary weights, or reduce an API invoice. Those are means or secondary outcomes. The purpose is to **increase accepted, autonomous development output per unit of human attention and scarce frontier-model allowance**.

> **Core design question:** Can EPIC complete more goals correctly, from start to accepted deliverable, by using role-specialized local models and better feedback loops—without increasing churn, unsafe actions, or hidden manual rescue work?

## 2. Why this initiative exists

EPIC divides development into planning, plan review/reconciliation, implementation, implementation review/remediation, deterministic validation, and final verification. That role separation can improve quality, but repeated review loops and restarts can turn apparently cheap individual calls into substantial total usage and calendar time. Some runs reach failure or escalation without delivering the intended outcome.

Local inference can remove dependence on subscription usage ceilings **only if** the end-to-end process remains sound. A local model that generates more low-quality patches, false-positive reviews, unnecessary remediation, or blocked runs may increase total workload and human intervention despite costing no vendor tokens.

The central research program therefore has **two coupled tracks**:

1. **Model specialization:** Determine whether Qwen 4B and 9B models can reliably perform EPIC's **implementation** and **implementation-review** responsibilities; improve them with role prompts, evaluation, and later permitted weight adaptation.
2. **Systemic churn reduction:** Study historical high-rework, failed, escalated, reopened, or restarted goal families to identify root causes and determine whether better model selection, role contracts, context, review criteria, recovery, or other orchestration changes would improve autonomous completion.

Do not assume that the model was at fault when an EPIC run failed. Workflow, tooling, environment, policy, data, and human decisions can be causal.

## 3. What success means

### Primary outcome — autonomous accepted throughput

**Autonomously accepted goal families per week:** count distinct, comparable EPIC goals that reach an **independently accepted deliverable** without an **unplanned human intervention** in the measured period. An accepted deliverable must satisfy mandatory acceptance criteria and independent validation, not merely carry `COMPLETE_LOCAL` status. Planned approval gates remain mandatory where policy requires them; report planned approvals separately from unplanned rescue/intervention.

Measure this alongside **autonomous acceptance rate**:

`independently accepted goal families with no unplanned human rescue / eligible attempted goal families`

Define an eligible goal and goal family before the experiment. Group retries, reopening, restarts, related re-submissions and near-identical patches under the same family to avoid inflating throughput with repeated attempts.

### Supporting metrics

| Metric | Operational definition | Why it matters |
|---|---|---|
| **Frontier-usage reliance** | Provider calls and provider-reported input/output/cache/reasoning usage made by EPIC, by role and goal family; distinguish subscription-metered allowances, actual billed API charges, and unknowns. | Tracks consumption of limited external capacity. Do not equate historical reported tokens with remaining subscription quota. |
| **Human rescue burden** | Count and active minutes of unplanned interventions per accepted family: manual re-prompt, worktree repair, goal reopening, bypass, unexpected approval, or hand-fix. | Protects the user's attention and day-to-day work. |
| **Churn / rework burden** | Review and remediation cycles, repeated findings, failed validations, restarted runs and reopened goals *per goal family*. | Identifies work that did not advance the deliverable. |
| **End-to-end elapsed time** | Time from first eligible submission to independently accepted deliverable, across interruptions/restarts; also report active worker time. | Long inference is acceptable, but prevent endless loops and stalled queues. |
| **Queue effectiveness** | Accepted families per week, backlog age, stuck jobs, effective utilization, and completion after restart. | Measures actual capacity of the Pro as a worker. |
| **Model quality** | For implementation: test/criterion pass, defect severity, scope adherence; for review: confirmed blocking-defect recall, precision, evidence grounding, and false-positive churn. | Prevents optimizing away needed quality gates. |

**Guardrails (must not regress):** security and policy boundaries; independent validation; no unapproved push/merge/deploy; no accidental PHI/secret exposure; no silent frontier fallback; no bypassed protected-scope approvals; comparable task difficulty/quality; stable MacBook Air responsiveness. Record serious defects and regressions even if runs ultimately complete.

**Priority order:** (1) safe, independently accepted outcome; (2) low human rescue burden; (3) low capped-frontier reliance; (4) low avoidable churn; (5) reliable queue throughput; (6) electricity/dollar efficiency and per-token latency. The measures interact—do not improve one by hiding failures in another.

**Targets:** Do not invent a numerical autonomous-success or savings target from the current descriptive data. Establish a cause-labeled historical baseline and controlled pilot first, then set explicit thresholds and stop/go criteria by task tier and role. For an initial experiment, target **zero unapproved frontier calls and no changes to live role defaults**, which are directly enforceable.

## 4. Verified starting baseline (November 5, 2026 audits)

These are reported audit observations, **not yet independent root-cause or billing findings**.

| Area | Observed baseline | Interpretation limit |
|---|---|---|
| Historical runs | 338 distinct saved run IDs in 7 repositories, Sep 1–Nov 5, 2026 | Not necessarily 338 distinct goals. Repeated attempts and reopens may appear as new runs. |
| Saved terminal states | 41 `COMPLETE_LOCAL`, 187 `FAILED`, 94 `ESCALATED`, 8 `CANCELLED`, 6 `BLOCKED`, 2 `PAUSED_USAGE` | Not equivalent to actual accepted completions, avoidable failures, or model error rates. |
| Usage coverage | 230 runs with at least one usage event; 1,103 of 1,141 invocation events contained usage objects | Missing usage must not be treated as zero. |
| Recorded token volume | 1,226,789,419 normalized tokens | Includes repeated cached reads and incomplete run coverage; not peak context, billed spend, or subscription allowance burned. |
| Implementation worker | 650,434,952 reported tokens (~53.0%) | Includes repairs and repeated calls. |
| Implementation reviewer | 329,304,048 reported tokens (~26.8%) | Large candidate for experimentation, but may reflect repeated context/cached usage. |
| Claude reported cost | $499.82 total, including $339.95 attributed to implementation review | Cost-envelope data, not verified payment or marginal expenditure. Codex costs unknown. |
| Candidate evidence | 88 runs with a mechanical minimum of criteria + validation + verification + patch | Not 88 automatically reproducible or independently labeled benchmarks. |

**Current audited role bindings (at inspected checkout `7754806`, subject to drift):** planner Claude Opus 5.5; plan reviewer GPT-6.1 Sol; plan reconciler Claude Sonnet 5.5; implementer GPT-6 Luna; implementation reviewer Claude Opus 5.5; final verifier GPT-6 Luna. Live project overrides and historical runs may differ. The Codex adapter uses `exec --json` and `--ignore-user-config`, and did not pass `--oss`/`--local-provider` in the audited version. Existing adapter support is not yet proof of local-model compatibility.

**Interpretation:** These observations demonstrate **material churn and a large implementation/review workload**. They do **not** show that Qwen will reduce churn, which failures are caused by model decisions, or what share of provider subscription limits can be recovered. Those are research questions.

## 5. Model specialization thesis

Use **Qwen3.5-4B** and **Qwen3.5-9B** as two primary candidates for both roles:

- **Implementer:** transform an approved goal and bounded context into an in-scope patch, use approved tools, run relevant checks, and return testable evidence. A working chat completion alone is insufficient; full implementation requires tool-capable execution and sandbox discipline.
- **Implementation reviewer:** independently assess a diff against the approved plan, criteria, code/context and validation evidence; identify genuinely blocking defects with grounded file/evidence references, avoid invented findings and avoid needlessly restarting cycles.

Start with **unchanged base weights** and role-specific prompt/schema/context configurations. Compare 4B and 9B under the same evaluation contract, and test **cross-role combinations** (e.g., 4B implementer + 9B reviewer) rather than assuming two independently optimized roles maximize end-to-end quality. If recurrent, demonstrable failures remain, consider separately trained LoRA/QLoRA adapters, then more experimental direct weight-editing / Weight-Space Programming. Training/weight edits must have documented data provenance and licensing/provider-permission review; frontier-generated outputs are not automatically permitted training data.

**Do not conflate:** (a) a bounded artifact-only reviewer, (b) an agentic reviewer that uses tools to inspect a repo, and (c) an implementer that writes and tests code. They are different capability milestones. Do not substitute a role into the real EPIC workflow based solely on JSON-schema success or short-prompt benchmarks.

## 6. Autonomy and efficiency are whole-workflow properties

EPIC's multiple gates must converge on a deliverable, not simply generate more review artifacts. Study:

1. **Upstream ambiguity:** Was the goal or approved plan underspecified, causing downstream disagreement?
2. **Implementation quality:** Did the implementer repeatedly misinterpret acceptance criteria, use tools incorrectly, or fail deterministically checkable requirements?
3. **Review quality:** Did the reviewer find independently valid blocking defects, miss defects, manufacture issues, or demand improvements beyond approved scope?
4. **Feedback alignment:** Were reviewer findings concrete, reproducible, uniquely identified, and actionable for the same implementer?
5. **Loop economics:** Did retries improve acceptance probability, or repeat the same error until a fixed cycle limit caused escalation?
6. **Environment and orchestration:** Did external dependency failures, context truncation, schema failures, adapter limitations, stale worktrees, timeouts, usage caps or state-machine behavior cause failure independently of the underlying model?
7. **Goal-family continuity:** Did reopening or restarting lose hard-won context and repeat expensive work rather than resuming an intact checkpoint?

A local model may help by making retries inexpensive in subscription terms, but **unbounded retries are not autonomy**. Favor explicit termination rules, evidence-based escalation, preserved checkpoints, and interventions targeted to a diagnosed failure cause.

## 7. Target architecture

```text
MacBook Air — interactive control and research plane
  - Existing EPIC repo, historical run evidence, benchmark curation
  - Thin status/approval client; independent day-to-day development
          |
          | private Tailscale / authenticated SSH; versioned fixtures/results
          v
Intel MacBook Pro — eventual durable execution plane
  - Single-worker queued jobs + recoverable checkpoints
  - EPIC workflow + isolated Git worktrees + deterministic validation
  - Local Qwen 4B / 9B inference, versioned role configs/adapters
  - Append-only run events, metrics, artifacts, escalation reasons
          |
          v
GitHub — reviewed history and accepted changes, not live telemetry
```

**Near-term:** run llama.cpp/local Qwen on the Pro and move safe EPIC benchmark fixtures to it, while the Air retains the authoritative existing EPIC checkout and historical evidence. **Later:** migrate controlled, opt-in EPIC execution to the Pro with its own durable queue; the Air need not remain online. Observe near real time from the Air via private authenticated access, with progress, active role/model, checkpoint, validation, churn counters, and safe intervention requests. Existing `agent-observability` can be evaluated as a read-only presentation layer; no EPIC ingestion was established in the audit.

**Hardware facts:** Intel Core i7-9750H (6C/12T), 32 GB DDR4, Radeon Pro 5300M 4 GB, ~500 GB SSD, macOS x86_64. Ollama on Intel macOS is CPU-only per the host audit; llama.cpp may allow CPU inference and experimentally useful Metal offload. The device can plausibly host quantized 4B/9B models, but actual inference speed, stable context size, model quality and GPU support were **not measured**. The worker must be resumable, bounded, and safe under prolonged execution; long runtimes are acceptable.

## 8. System constraints that remain non-negotiable

- Preserve independent validation and severity-aware review. Do not maximize completion rates by relaxing acceptance criteria or silently hiding findings.
- No autonomous push, merge, or deployment without a separate, explicitly authorized policy change. `COMPLETE_LOCAL` may be a valid local artifact milestone; it is not the same as production release.
- Use isolated worktrees, least-privilege tools, deterministic validation, approved project boundaries, and explicit human authorization for protected changes.
- Never automatically fall back to a subscription-capped frontier model in experimental or routine local-first mode. Any permitted escalation has a clear user approval and accounting record.
- No PHI, sensitive client information, live production secrets, or credentials in local research prompts, exported historical bundles, or logs without a separately approved security/data design.
- Keep model identity/revision/quantization, prompt version, experiment condition, seed/settings, frozen code commit, output, test results, and evaluation rationale for reproducibility.
- Verify Tailscale peer/SSH connectivity, remote service security, FileVault reboot recovery, lid/power behavior, and job recovery before promising a fully unattended worker.
- Keep the MacBook Air responsive and independent of Pro work. The Pro must continue queued tasks across Air disconnections and handle failure/restarts with durable state.

## 9. Research phases and decision gates

| Phase | Question | Output / gate |
|---|---|---|
| **0 — Root-cause baseline** | Why did goals churn, escalate, fail or restart? Which causes are model-related vs operational? | Goal-family taxonomy, ranked churn cases, verified acceptance evidence; no unsupported claims of model failure. |
| **1 — Local model capability** | Can Qwen 4B/9B follow EPIC reviewer and implementer contracts on Pro? | Structured reviewer and sandboxed tool-capable implementer tests, runtime stability, complete trace. |
| **2 — Matched historical replay** | Do local models prevent known failure modes and avoid new ones? | Case-level paired findings; complete-churn replay where feasible; independent labels and sealed holdout. |
| **3 — Role specialization** | Do prompts/context or permitted adapters/weight edits improve *whole-workflow* acceptance? | Versioned variants, ablations, holdout improvement without safety or quality regressions. |
| **4 — Opt-in EPIC integration** | Can a local model be routed through existing role contracts and safety gates? | Compatible tested adapter; reversible per-role routing; no silent fallback. |
| **5 — Durable autonomous worker** | Can the Pro complete a queue unattended with minimal frontier calls and human rescue? | Recoverable single-worker queue, remote observability, accepted deliverables and full-system KPIs. |

Phases are **logical gates, not necessarily serial activities**: hardware/runtimes and historical case curation can proceed in parallel. Do not enable a local model as a live default solely because it performs well on a few bounded fixtures.

## 10. Decisions and open questions

**Decided:** Success is accepted autonomous EPIC output and freed subscription capacity, not lowest per-token latency; the Pro is the eventual worker, Air the primary workstation/control plane; compare Qwen 4B and 9B in implementation and implementation review; examine high-churn escalation/restart families; preserve all existing safety gates.

**Still to resolve with measured evidence:**

- Which individual *goal families* consumed the most retries, review cycles, reopenings, human rescue, elapsed time and usage?
- What proportion of preventable churn arose from poor implementation vs reviewer false positives vs plan/context issues vs infrastructure/orchestrator faults?
- Do 4B, 9B, and asymmetric implementer/reviewer combinations converge faster or more reliably on accepted patches?
- What context/tool features must a local agent support before EPIC role replacement is credible?
- What is the appropriate abstain/escalate policy when local reviewers are uncertain, while still protecting capped frontier allowances?
- What rights and provider terms permit the desired future weight adaptation, and how can independent, permitted training examples be obtained?
- What is the true subscription-quota impact of current CLI calls? Existing cost envelopes and token events do not settle that question.

## 11. How to use this document

Treat this as the **north-star charter** whenever role-level experiments, adapter implementation, model-size arguments, or training ideas threaten to obscure the overall objective. Use the companion **Churn Analysis and Qwen Experiment Plan** for case selection, benchmark construction, comparative evaluation, instrumentation and stop/go decisions.

**Before accepting any change, ask:** Does it lead to more independently accepted deliverables with fewer unplanned interventions and fewer capped-frontier calls, while preserving safety and recoverability? If not, it is not yet a demonstrated EPIC improvement.
