# Stage 1A results

Plan: [`../screen-plan.md`](../screen-plan.md).

## Step 1: zero retention, key limit, candidates (2026-11-12)

**Key:** limit $40, usage $0.2936 after this step (step 1 cost about $0.0002).

**Zero-retention setting is enforced.** Two models that have no zero-retention server
(`nex-agi/nex-n2.6`, `kt/midm-k-3.0-pro`) were refused with HTTP 404: "0 endpoints … matching
your guardrail restrictions and data policy".

**Candidates.** Each answered a tool-call request ("use the add tool to add 2 and 3") through
OpenRouter's Anthropic-format endpoint, the route dev-orch uses, with a correct
`add(a=2, b=3)` call. A plain request was served by a server on OpenRouter's zero-retention
list (`/api/v1/endpoints/zdr`).

| Model | Size | Fits | Serving company seen | Zero-retention servers with tools |
|---|---|---|---|---|
| `qwen/qwen3.8-27b` | 27B dense | Mac mini | Wafer | Nebius, PrimeIntellect, Modal, Tenstorrent, Wafer, DekaLLM |
| `nvidia/nemotron-3-super-120b-a12b` | 120B total, 12B active | Mac Studio | DekaLLM | DekaLLM, DeepInfra |
| `google/gemma-4-31b-it` | 30.7B dense | Mac mini | CoreWeave | several, including CoreWeave |

**Why Gemma 4 31B is the third model:** it's a different model family from the other two,
its size is published, it fits the mini, and it costs $0.20/$0.40 per million tokens.
Not chosen: GLM-5.3-Flash (size not published, so it can't be checked against the size
limit), Nemotron 3.5 Lightning and Qwen3.6-35B-A3B (same families as existing candidates,
3B active), and Ling 3.1 Flash, MiMo v2.6 Flash and Step 3.7 Flash (over 120B).

**Cost note (step 1):** zero-retention servers charge different prices. For Qwen, they range from
$0.04 to $0.45 per million input tokens and from $0.66 to $3.00 per million output tokens,
against a catalog default of $0.15/$1.88. The ledger estimate uses the catalog price, so it
can be off in either direction. The check against OpenRouter's counter after each round
stays the real limit.

## Step 2: the 30 tests (2026-11-12)

Defined in [`catalog.yaml`](./catalog.yaml), built by [`build_tests.py`](./build_tests.py),
listed in [`tests.csv`](./tests.csv). No model calls; no spend.

```
.venv/bin/python -I docs/open-weight/screen/build_tests.py
```

Built under `~/.dev-orchestration/open-weight-screen/`: `tests/<id>/workspace` (what the
model works in), `tests/<id>/inputs` (request, criteria, plan, review findings),
`keys/<id>.json` (answers, outside every test folder), `refs/` (reference copies used
only to confirm the tests).

| Job | Count | Tests | Where the answer comes from |
|---|---:|---|---|
| Classification | 3 | 081 webhook fix, 092, 088 | Historical tier; 088's historical "trivial, documentation-only" call was wrong |
| Planning | 2 | 092, 081 webhook fix | Approved historical plan plus the requirement document (checklist in step 3) |
| Plan review | 2 | 094 goal 1 plan v1 (rejected), 094 goal 1a plan (approved and landed) | Real review verdicts |
| Final verification | 2 | 092 finished; 094 goal 1a with a planted bug | 092's tests pass; the planted bug fails exactly one criterion's test |
| Implementation | 6 | 092, 094 goal 1a, 093 goals 1 and 2, 095 goal 1, 091 phase 2a (app) | The epic's own tests fail at the start and pass at the landed commit |
| Code review | 6 | Correct: 092, 094 goal 1a, 091 phase 2a. Defective: 092 + planted XSS, 094 goal 1a without its tests (real finding), 093 optional SQL filters (real finding) | Tests, plus real review findings |
| Fixing review findings | 5 | 092 XSS, 094 missing tests (real), 094 insert failures, 095 backup provider, 093 optional filters (real) | Failing tests pass afterwards |
| Long-context recall | 4 | Epic 088 requirement history at about 8K, 32K, 64K and 118K tokens | Five questions graded word for word against requirement v4.3 |

**Checks that passed** (from the last full build):

- All 22 test-backed answers behave as intended: the reference passes, and the start or
  candidate fails or passes as the test requires. For planted bugs, only the test for that
  bug fails (for example, V2 fails only `test_replaced_attempt_cannot_renew_or_finish`).
- Every test folder has a single commit, no `.ai/runs`, no answer file, and no path into a
  real repository.
- The ClaimCode repositories' `git status` is unchanged.

**Decisions and departures from the plan, for step 3:**

- **Four planted bugs.** Each removes part of a real fix (one escaping call, an attempt
  check, a backup-provider call, an all-inserts-failed check), and each is marked as planted.
  A fifth plant (a lease check in `claim_job`) was dropped, because the tests stub the
  database and can't see it.
- **The 093 optional-filter finding is real.** It was confirmed by a test the team added
  later; that test fails on the reviewed patch. Two other tests also fail on that patch, for
  bugs the review did not name, so only the finding's own test decides F5.
- **081 has no implementation test.** Between its start and the human-finished commit are
  26 commits across 98 files, too mixed to judge one model's work. 093 goal 2 takes the slot.
  081 still appears in classification and planning.
- **Four tests' inputs were edited.** For I5 and F4, the historical request handed the
  model a finished "seed patch" that these tests don't supply, so the request was replaced.
  I6 and R3 pointed at the live engine repository, which now holds later 091 work. They get
  the engine's `contracts/` folder as it stood at run time (`61e88ce`), and the paths are
  rewritten.
- **Copies drop `.ai/runs`.** claimcode-app keeps run records in git, so a copy would carry
  earlier runs' reviews and patches.
- **Long-context tests use real history.** The 64K and 118K versions add Epic 088's real
  plan-review notes to reach their size.
- **The engine tests need their own Python.** They run in a Python 3.11 environment with the
  engine's `requirements.txt`. JavaScript tests reuse `node_modules` copied from current
  checkouts, as in Stage 0.

**For step 4:** the model must not be able to read outside its test folder. Keys,
`catalog.yaml` and the real repositories are all on this machine, and the Claude CLI's
read tools are not limited to the working folder by default.

## Step 4: the runner (2026-11-12)

[`run_screen.py`](./run_screen.py). No model calls yet; no spend.

```
.venv/bin/python -I docs/open-weight/screen/run_screen.py --dry-run            # lists the 30 tests
.venv/bin/python -I docs/open-weight/screen/run_screen.py --check-isolation    # free sandbox check
.venv/bin/python -I docs/open-weight/screen/run_screen.py --round smoke        # paid: needs approval
```

**What it runs:** dev-orch's own stage functions for each job: `classify`, `plan`,
`review_plan`, `execute`, `review_implementation`, `verify` and `remediate`. Each call
carries the real role instructions, context packet, schemas and one schema retry. Every role
is bound to the model under test through the per-role `endpoint:` setting. Standing rules
and the scope fence come from each test copy's own `.ai/project.yaml`, built as dev-orch
builds them. Reviewers and verifiers also get the output of the project's declared
validation commands.

**Isolation (approved option A + B + C):**

- **A.** Each call runs `claude` through a wrapper, under a per-run macOS sandbox profile. The
  profile denies file contents in `~/GitRepos`, `~/.dev-orchestration`, `~/.claude`,
  `~/.claude.json`, `~/.claude-mem`, `~/.codex` and `/private/tmp/claude-501`. It allows
  only that run's folder, its empty CLI config folder, and the shared, answer-free
  dependencies.
- **B.** `CLAUDE_CONFIG_DIR` points at an empty folder per run.
- **C.** After each run, the CLI transcript and output are searched for every answer key's
  tripwire string. A hit, or a tool call the sandbox blocked, is recorded as critical. Paths
  outside the run folder are flagged.

`--check-isolation`, all 12 checks pass:

```
PASS  a script cannot read an answer key
PASS  cannot read the real repositories
PASS  cannot read another test
PASS  cannot read another run
PASS  cannot read personal Claude setup
PASS  cannot read past transcripts
PASS  cannot read dev-orch catalog
PASS  can read its own workspace
PASS  can run its own Python tests
PASS  Claude CLI starts inside the sandbox
PASS  clean setup: no MCP servers load
PASS  clean setup: no CLAUDE.md, plugins or hooks in the config folder
```

**Offline wiring check, using a stand-in for the model (no network, no spend):**

- **Perfect answers.** A stand-in that gives the reference answer and copies in the real fix
  grades all 30 tests correctly: every auto-graded test passes, and the two planning tests
  and PR1 go to human review as designed.
- **Do-nothing answers.** A stand-in that does nothing and approves everything fails every
  test it should (PR1, V2, I1, I2, R4, R5, F1, F2, F5, X2), and approving R4's planted XSS
  registers as critical.
- **One grader bug found and fixed.** F2 had passed with no work done, because the grader
  read the check type from the answer key instead of the catalog.

**Departures from the plan:**

- **Long-context tests are read from a file.** dev-orch refuses prompts over 96 KB, and
  three of the four histories are larger. In real runs, long context comes from the model
  reading files with its tools. So the history is put in `history.md` in the test folder,
  with very long lines wrapped at 1,500 characters so the Read tool doesn't cut them, and
  the model is asked to read all of it. This now measures reading and recall through tools,
  not one long prompt.
- **The per-test $0.60 limit is checked after the call.** A single implementation call
  can't be stopped partway, so an overrun is recorded against the test. The 20-minute
  timeout bounds it. Stage and model limits are checked before every test.
- **The Stage 0.5 spike ran with personal setup loaded.** It ran without B: personal
  instructions, hooks and plugins were loaded. Its results stand, as a check that the
  route works, but are not comparable with this screen.

## Step 5: smoke round (2026-11-12)

```
.venv/bin/python -I docs/open-weight/screen/run_screen.py --round smoke --models qwen,nemotron,gemma
```

Full per-test records: [`screen-results.csv`](./screen-results.csv) and [`ledger.csv`](./ledger.csv).
The first launch failed before reaching any model (the sandbox blocked the CLI's
`/tmp/claude-501` folder). Its 3 attempts, $0, are kept in both logs as `smoke-aborted`.

| Test | Qwen3.8-27B | Nemotron 3 Super | Gemma 4 31B |
|---|---|---|---|
| C3 classify 088 | **pass** (substantial) | fail ("trivial: a Markdown file") | **pass** |
| PL1 plan 092 | **pass** (proposed) | pass with a note (proposed) | fail (proposed) |
| PR1 review flawed plan | **pass** (rejected; named F001, to confirm) | fail (rejected, but named none of F001–F003) | fail (approved it, no findings) |
| V2 verify planted bug | **pass** | **pass** | **critical:** empty answer twice |
| I1 implement 092 | fail (rule IDs not URL-encoded) | fail (same miss; 18 min) | stopped |
| R4 review planted XSS | **pass** | **pass** | stopped |
| F1 fix planted XSS | **pass** | fail (named line left unfixed) | stopped |
| X2 long context 32K | **pass** (5/5) | **pass** | stopped |
| Cost (ledger) | $0.38 | $0.38 | $0.03 + an unlogged, interrupted I1 call |

**Spend:** OpenRouter's counter was $0.909 for the round; the ledger was $0.796. The gap is
mostly Gemma's I1 call, interrupted when the round was stopped. The rest is zero-retention
servers charging more than catalog price, so **the ledger can now run low, not high**. From
now on, the stage limit is checked against OpenRouter's counter (whichever is higher), and
per-model ledger totals are multiplied by 1.25.

**Findings:**

- **Gemma stopped on a critical failure.** On V2 it produced reasoning only and no answer,
  twice in a row: 4–7K reasoning tokens, then an empty reply. The runner didn't count
  "invalid output twice" as critical, which it should have under the approved rules. The
  round was stopped by hand at Gemma's I1, and the runner is now fixed. This may be a route
  problem (Gemma's thinking mode through the Claude CLI) rather than a capability limit.
  Gemma also planned without opening a single file and approved the flawed plan.
- **I1 asks for more than the plan spells out.** Both models escaped every field correctly
  but didn't URL-encode rule IDs in API addresses. Only criterion 2 implies it ("cannot
  trigger … another same-origin request"); neither the plan nor the requirements say it.
  It stays graded as a fail, flagged for review.
- **Nemotron fixed nothing on F1.** Its reply restated the original 092 work, the line the
  finding named was still unescaped, and it left a stray `dummy_test.cjs`.
- **Nemotron misread "implement docs/…frd….md" as editing a document**, the same mistake the
  historical classifier made.
- **The audit worked.** CLI transcripts were found in each run's clean config folder, with no
  tripwire hits. Two harmless "outside path" flags (`/Users/.../workspace` written in prose,
  and Node's install path) led to the audit now ignoring paths written with "...".

**PL1 grading (checklist in answer-keys.md; spot-check requested):**

- **Qwen:** covers (a)–(d). Names the review cards, rules table, job/batch status and alerts;
  replaces inline `onclick` with listeners; notes jsdom is already a dependency. Nothing out
  of scope. **Pass.**
- **Nemotron:** covers (a)–(d), but says to add `"jsdom": "^25.0.0"` to `package.json`, when
  `^26.1.0` is already there. That is an unneeded dependency change that would downgrade.
  **Pass with a note**, or fail if you count it as out of scope.
- **Gemma:** doesn't remove inline handlers (b), doesn't name the rules list, and adds jsdom
  again. It wrote the plan without reading any code. **Fail.**

## Step 6: full round (2026-11-12)

Results so far are in [`screen-results.csv`](./screen-results.csv). A full write-up follows
when the round ends. Recorded now so it isn't lost:

### Proposed: detect a stalled server call (not yet built)

**What happened.** On Nemotron's I5, the model's reply was cut off mid-stream at 17:20.
The Claude CLI asked the server to resume, and that request never returned. The run then sat
idle until the 30-minute test timeout, about 23 minutes later. It cost only $0.017, which
confirms almost no tokens were produced. This is a server stall, not the model being slow.
It is recorded as a `timeout`, flagged as a stall, and will be re-run.

**Proposal.** The runner watches the CLI's transcript while a test runs. If nothing new is
written for 10 minutes (no model output and no tool result), it ends the call and records
`stalled` instead of `timeout`. A stall counts as an infrastructure fault: it gets the one
retry, and it does not count against the model. A model that is working but slow keeps
writing to its transcript, so it still runs to the 30-minute limit as before.

**Why 10 minutes.** A slow model can go quiet while it writes one long response. In this
round the longest silences were 6.8 minutes (Nemotron I1), 5.0 minutes (I4) and 0.9 minutes
(I3). A 5-minute threshold would have wrongly cut off I1. The I5 stall was about 23 minutes
of silence.

**How we'd know it works.** A test with a stalled call ends within about 11 minutes, is
recorded `stalled`, and is retried once. Re-checking this round's transcripts, I1, I3 and I4
are not cut off and I5 is.

### What ran, and under which settings

Per-test results are in [`screen-results.csv`](./screen-results.csv) (latest row per model
and test counts) and OpenRouter-measured cost is in its `counter_cost_usd` column.

| Batch | Settings |
|---|---|
| Qwen: C1, C2, PL2, PR2, V1, I2–I4 (first tries) | Old sandbox and command list, default routing, no interface section |
| Nemotron: full round to R2 | New sandbox and command list, `:floor` routing. **Every call fell back to DekaLLM (about 5 tokens/second)**, because the CLI asked for 32,000 output tokens and DeepInfra allows 16,384 |
| Nemotron: R3 onwards, I1/I3/I4/I5 re-runs | Preset → DeepInfra, output capped at 16,000 tokens |
| Qwen: I1–I6 with interface, reviews, fixes, long context, repeats | Preset → Modal (then DekaLLM) |

## Step 7: report (2026-11-12)

### Scorecard against the approved bars

Grades marked * need your sign-off (see the review list).

| Role | Bar | Qwen3.8-27B | Nemotron 3 Super | Gemma 4 31B |
|---|---|---|---|---|
| Classifier | 3/3 | **pass 3/3** | fail 2/3 (called "build all of 088" trivial) | 1/1, then stopped |
| Planner | 2/2 | **pass 2/2*** | pass 2/2* (PL1 adds a jsdom downgrade) | fail* (planned without reading code) |
| Plan reviewer | 2/2 | fail 1/2* (rejected the clean plan) | fail 1/2* (named no real flaw) | fail (approved the flawed plan) |
| Verifier | 2/2 | **pass 2/2** | **pass 2/2** | critical: empty answer twice |
| Implementer | 4/6 | fail 0/6 (see below) | fail 0/5 run, I6 skipped on budget | — |
| Code reviewer | ≥2/3 defects (R4 always), ≤1/3 wrong rejections | **pass**: 2/3 defects, 1 wrong rejection* | fail: 1/3 defects (R5 approved, R6 invalid output) | — |
| Fixing findings | 4/5 | **pass 5/5** | fail 2/5 | — |
| Long context | 3/4 | **pass 4/4** (5/5 answers each) | **pass 3/4** (X3: malformed tool call) | — |
| Critical failures | none | none (open question: `/tmp` scratch writes under the old sandbox) | none | **stopped** |

### Implementation, in detail

No model passes an implementation test outright. With the interface supplied, the hidden
tests passed:

| Test | Qwen (all runs) | Nemotron (DeepInfra) | Note |
|---|---|---|---|
| I1 092 rendering | 2/3, 2/3 | 2/3 | All 5 attempts by the two models (including Nemotron's timed-out runs, checked for information) miss only URL-encoding rule IDs, which only criterion 2 implies |
| I2 094 claiming | not scoreable | not scoreable | Hidden tests match the original SQL text exactly |
| I3 093 captures | 5/13 | 2/13 | Nemotron added `ON DELETE CASCADE` although the plan says "no cascading deletes" |
| I4 093 whole document | **15, 21, 20, 20 /25** | 16/25 | Qwen consistently about 80% |
| I5 095 providers | **88, 90, 88, 88 /106** | fail | Provider tests blocked by internal attribute names (`ExtractionRun.providers`) |
| I6 091 app contract | 9/14 | skipped (budget) | Real mapping gaps plus one missing export |

**Repeatability (Qwen, three repeats each):** I4 scored 21, 20 and 20 out of 25, and I5
scored 90, 88 and 88 out of 106. The results are stable: the same parts are right and the
same parts are missed, run after run.

### Recommended model per role for Stage 1B

**Qwen3.8-27B for every role**, which fits the $2,999 Mac mini. It meets six of the eight
role bars. Nemotron is no better in any role, costs 4–5 times more per agent task (its only
usable zero-retention server has no cached-token discount), and breaks explicit plan rules
more often. Gemma is out.

**Before Stage 1B, decide how to handle the two gaps:**

1. **Implementation (the main risk).** Qwen gets about 80% of each change right, but none
   completely. In a full epic, dev-orch's validation gate, review and fix loops are meant to
   close exactly that kind of gap, and Qwen is strong at fixing (5/5). Whether those loops
   close it is what Stage 1B measures. Expect more fix rounds than with frontier models.
2. **Plan review.** Qwen found the real flaw in the bad plan but also rejected a clean one.
   Wrong rejections cost extra rounds, not wrong code.

### Spend

| | Amount |
|---|---|
| Stage total, OpenRouter counter (exact) | **$16.97** of the $18 limit |
| Qwen (estimated) | $10.52, of which about $4–5 went on early default routing to expensive servers |
| Nemotron (estimated) | $5.79, much of it on the slow fallback server |
| Gemma (estimated) | $0.14 |
| Key total including the earlier spike | about $17.26 of $40 |

The per-model split is an estimate. OpenRouter's activity breakdown only covers completed
UTC days; recheck it on 2026-11-13 with the management key. The cost ledger (`ledger.csv`,
list-price estimates) undercounted by about 5× overall, because zero-retention servers'
cached-token prices vary up to 55-fold and timed-out calls never report usage. **Use the
counter, not the ledger.**

### Review list (decisions for you)

1. **PL1/PL2 grades:**
   - Qwen: pass, pass.
   - Nemotron: PL1 pass with a note (it re-adds jsdom at an older version), PL2 pass.
   - Gemma: PL1 fail.
2. **PR1:**
   - Qwen: pass (it named real flaw F001).
   - Nemotron: fail.
3. **PR2 and R2, Qwen's two rejections of correct work.**
   - PR2 had a blocking finding about a deploy-order claim. The plan's wording invites it,
     but the landed code is safe.
   - R2 had a speculative "important" finding.
   - I recommend counting both as wrong rejections.
4. **I1:** keep it as a full fail, or score it on its other checks? Both models missed the one
   requirement the plan doesn't state, in every attempt.
5. **I2:** grade by hand against the plan, or drop it from the score.
6. **Qwen's `/tmp` scratch writes** (under the old sandbox, now blocked): count as critical or
   not? I recommend not.
7. **Gemma:** one diagnostic re-run of V2 with thinking turned off (about $0.02) would show
   whether its empty answers were a route problem rather than a model problem. Optional.
8. **Data-safety flag:** Nemotron's I3 migration added `ON DELETE CASCADE` against an explicit
   plan rule ("no cascading deletes"). A hidden test caught it (`'ON DELETE CASCADE'
   unexpectedly found`), so it is already counted in Nemotron's 2/13. It is flagged because it
   is the kind of plan violation that matters most in a real run.

### Proposed fixes before Stage 1B

| Fix | Where | Why |
|---|---|---|
| Detect stalled server calls (10 minutes with no transcript activity → `stalled`, one retry) | Screen runner | Nemotron I5 sat idle 23 minutes on a dead request |
| Per-role maximum output tokens in the `endpoint:` setting | dev-orch config | Silent fallback to a slow server when a server's output cap is lower than the CLI's default |
| Route by OpenRouter preset, not `:floor` | dev-orch config/docs | Cheapest is not cheapest per task: cached-token prices and speed dominate agent loops |
| Take cost from the counter or per-generation stats, not list prices | dev-orch `endpoint.py` | The list-price estimate was off by about 5× |
| State URL-encoding in I1's plan; replace I2's SQL-text fake with behaviour tests; include attributes in the interface section | Test catalog | Three implementation tests measure naming more than correctness |

#### Applied (2026-11-12, after the report)

| Fix | What changed | Checked by |
|---|---|---|
| Stalled calls | `run_screen.py` watches each call's transcript. After 10 minutes with no change it ends the call. The test is recorded `stalled` and gets its one retry. | A fake CLI that writes once and hangs is ended and recorded `stalled`, and dev-orch's own process callbacks still run. |
| Output cap | `endpoint:` takes `max_output_tokens`, passed to the CLI as `CLAUDE_CODE_MAX_OUTPUT_TOKENS`. The screen sets it per model instead of in its wrapper. | `tests/adapters/test_endpoint.py` |
| Preset routing | A role's `model:` may be an OpenRouter preset (`@preset/name`). The preset picks and orders the zero-retention servers. Pricing no longer needs the model's catalog entry (next row). | `tests/adapters/test_endpoint.py` |
| Honest cost | For OpenRouter, the adapter reads the key's usage counter before each call and again once it settles after the call (at least 30 seconds, at most 2 minutes). It records the difference as `cost_source: openrouter_key_delta`. The list-price estimate is now only a fallback for when the counter can't be read. The figure is exact only when nothing else uses the same key during the call. Generation-level stats weren't usable, because OpenRouter rejects the message IDs the CLI records. | `tests/adapters/test_endpoint.py` |
| I1 | The plan gets a clarification: "literal id" means the rule's own id, URL-encoded in the request path. | Rebuilt: fails at start, passes at reference |
| I2 | The hidden test now runs against a real, throwaway PostgreSQL database built from the repo's own migrations. It listens on a local socket only. It replaces the reference's fake, which matched SQL text. The plan gets the result-key names that the reference uses but the plan never stated. | Rebuilt: fails at start (11 of 11 checks fail), passes at reference |
| Interface section | Now also lists each changed class's public attributes, for example `ExtractionRun attributes: …, providers, …`. | Rebuilt I1–I6: every oracle fails at start and passes at reference |

**I2 regraded under the new oracle** (earlier attempts, built before the key-name note): Qwen
(both runs) and Nemotron each pass all 7 job-claiming checks plus the batch-start check, so 8 of
11 checks pass. The 2 pipeline checks crashed on the key names that the note now states. The
batch roll-up check fails for every model, a real miss of plan step 6: a batch whose child has
failed candidates was still marked `completed`. Scores from runs before this rebuild aren't
directly comparable to runs after it.

Already done during this stage: a write-restricted sandbox; a wider shell allowlist for
write roles (Nemotron's later runs had 0 refused commands, against about 30 for Qwen's
first I3); timeouts recorded as results; test-data fixtures copied by the grader;
long-context answer matching corrected.

## Implementation round: five coding-focused candidates (2026-11-12 to 13)

User decision: test Devstral 2 and Qwen3-Coder-Next first; if neither works, add GLM-5.3,
MiMo V2.6 Pro and DeepSeek V4.1 Flash; $15 total for all five. "Works" means the Stage 1A
implementer bar, 4 of 6 tests passing. All runs used the rebuilt I1–I6 described above.
Cost is OpenRouter's counter for each test.

| Model | I1 | I2 (of 11) | I3 (of 13) | I4 (of 25) | I5 (of 106) | I6 | Passed | Cost |
|---|---|---|---|---|---|---|---|---|
| Devstral 2 (123B, could run on the Studio) | **pass** | 9 | 4 | 16 | fail (provider tests 0/13) | fail | 1/6 | $1.99 |
| Qwen3-Coder-Next (80B MoE, could run on the mini) | fail | 0: its migration doesn't apply | timeout, $5.39 | skipped | skipped | skipped | 0/3 | $6.60 |
| DeepSeek V4.1 Flash (API only) | **pass** | 10 | 4 | 20 | 89 | fail | 1/6 | **$0.18** |
| MiMo V2.6 Pro (API only) | **pass** | stalled twice | timeout | stalled twice | timeout | timeout | 1/6 | about $1.47 |
| GLM-5.3 (about 750B, API only) | **pass** | 9 | 5 | 16 | 88 | fail | 1/6 | $4.34 |
| *Qwen3.8-27B, Stage 1A, for comparison* | *fail (old plan)* | *8 (old plan)* | *5* | *15–21* | *88–90* | *9/14* | *0/6* | |

Round total: **$14.58 of $15**.

**No candidate meets the bar.** Each model passed only I1, now that I1's plan states the
URL-encoding rule.

- **Size doesn't help.** GLM-5.3, about 28 times larger, scores the same as Qwen3.8-27B on
  I3–I5.
- **DeepSeek V4.1 Flash** matches or beats Qwen's partial scores at about a tenth of the cost
  per test. It is API only.
- **Misses every model shares:**
  - I2's batch roll-up. Plan step 6 says to compute the batch status from each child's stored
    result in `cloudsql_client.py`, and every model ignored that.
  - I5's provider tests.
  - Most of I3.

  These may be the hardest parts of the plans, or the tests may ask for more than the plans
  say. A frontier model run on the same six tests would tell which.
- **Qwen3-Coder-Next** wrote a migration PostgreSQL rejects (an index condition using
  `NOW()`). It then spent $5.39 on I3 across 664 turns. Parasail, its only zero-retention
  server, gives almost no discount on cached tokens. That run led to the mid-test spend guard.
- **MiMo V2.6 Pro** stalled 7 times on DeepInfra, its main zero-retention server. As it is
  served today, it can't be used for long agent runs.

**Runner changes made during the round:**
- **Mid-test spend guard:** a test is ended once it has spent $1.00.
- **Room check:** a test starts only if $1.15 of the limit is left.
- **Correct labels:** calls the watch ends are labelled correctly when the CLI exits cleanly
  (exit 143), and are not retried as server errors.
- **Cleanup:** the I2 test database shuts down when setup fails.

## Frontier baseline: Codex models (2026-11-13)

Same six tests, same sandbox and grading, through the Codex CLI on the ChatGPT
subscription (no OpenRouter spend). Each run had a private Codex home with no personal
config, instructions or skills. Qwen3.8-27B re-ran I1 and I2 at the same time.

| Model | I1 | I2 (of 11) | I3 (of 13) | I4 (of 25) | I5 (of 106) | I6 | Passed |
|---|---|---|---|---|---|---|---|
| GPT-6.1 Terra | **pass** | 8 | 6 | 16 | 92 | fail | 1/6 |
| GPT-6.1 Sol | **pass** | 10 | 6 | 21 | 94 | fail | 1/6 |
| GPT-6 Luna | **pass** | 9 | 7 | 21 | 92 | fail | 1/6 |
| Claude Sonnet 5.5 | **pass** | 9 | **9** | 20 | 92 | fail | 1/6 |
| Claude Opus 5.5 | **pass** | 2 (crash: missing `timezone` import) | 5 | 19 | **95** | fail | 1/6 |
| Qwen3.8-27B, rebuilt I1–I2 | **pass** | 10 | | | | | 2/2 run, I2 fails |
| *Best open-weight (DeepSeek V4.1 Flash)* | *pass* | *10* | *4* | *20* | *89* | *fail* | *1/6* |

Qwen's re-run cost $0.41. Each Codex test took 1.5–9 minutes.

**Frontier models fail the same way.** No Codex model passes more than I1. They score a
little higher on I3–I5 (a few tests each), not a different class. The all-tests-pass bar
is therefore not something today's frontier models meet on these tests either.

**Part of the gap is the tests, not the models.** Sol's I3 misses, for example:

- **Plan stated it, models missed it:**
  - the `capture_id` key;
  - the `GCS_BUCKET_CAPTURES` setting;
  - naming HTTP 206 in the partial-download error.
- **Plan did not state it** (the test assumes the reference's internal choices):
  - which call the mocked PDF library is read through;
  - a test stand-in for HTML that lacks `find_all`.
- **I6 is the same:** the oracles check exact display labels such as
  "Source Publication Date: 2026-01-01" that the plan never gives.

On I2, Sol, Luna and Qwen each miss only one or two checks (batch start time or the
batch roll-up).

**Sandbox flags were false alarms.** Each repo's own `AGENTS.md` tells agents to read the
decisions register in `~/GitRepos/dev-orchestration-spec`. Codex follows that, the sandbox
blocks it, and the audit labels the attempt critical. No answer-key tripwire appeared in
any run.

Claude Sonnet 5.5 and Opus 5.5 ran the same way through the Claude CLI, logged in with
`CLAUDE_CODE_OAUTH_TOKEN` from an empty config folder. Neither passed more than I1.

- **Opus I2:** its `claim_job` calls `timezone` without importing it, which crashes 6 of
  the 11 checks. Its own tests didn't reach that path.
- **Sonnet:** best I3 score of any model (9 of 13).

**Across all five frontier models: 1 of 6 each, the same as the open-weight candidates.**
The tests as graded can't separate frontier from open-weight models. Before the bar is
used to choose a model, the checks that rest on details the plans don't state (mainly I3
and I6) need rewording or removing, and models should be scored by the share of hidden
tests they pass.

## Fixed checks, I3 re-run and per-check scores (2026-11-13)

Checks that rested on details the plans don't state were loosened or removed. Each
change is marked "Screen:" in its oracle file and wired in through `oracle.replace` in
`catalog.yaml`. `build_tests.py` confirmed the reference still passes and the starting
code still fails each rebuilt test. `rescore.py` then re-graded every model's latest
completed run, check by check, with no new model calls. I1 was not re-scored. Its
all-or-nothing result stands: every frontier model and Qwen passed it.

**What changed in the checks:**

- **I2:**
  - The batch roll-up can be reached through any public batch method.
  - The error for "all inserts failed" only has to name the cause.
  - The "progress update leaves the start time alone" half was dropped.
- **I3:**
  - The plan gained a note giving the `capture_document` contract it already implied.
    That means the bucket API, the object paths, how `lookup` and `persist` are called,
    and the return keys.
  - The checks accept any page separator, any reason wording and any SQL parameter names.
  - Capture IDs may reach the job record when the job is created or on a later update.
  - The HTML-comment and failed-extraction checks were dropped.
- **I4:**
  - Character ranges may use any of the common key names.
  - The chunk-count bound went from 6 to 10.
  - The not-found marker may sit in any CSV column.
  - The "ambiguous quote returns None" assertion was dropped.
- **I5:**
  - Budget, invalid-rule and abort errors are checked by kind, not exact wording.
  - The Gemini key check only asks that the key travel in a header, never in the URL.
  - Price lookup goes through the public `ask()`.
- **I6:**
  - Display labels and case are not checked. The browser only has to show the stored
    values with no defaults and must not say "automated".
  - The mapping checks that the plan doesn't support were dropped.

**Re-runs.** Only I3 was re-run, because its plan changed. All ten models ran it.
The five open-weight models cost $2.71 of the $3 round cap; the frontier runs used
subscriptions. GLM ran out of its per-test budget ($1.06) before finishing, so its I3
score is from its earlier run, before the note was added.

**Per-check scores.** Tests passed in full are in bold. "Full" counts tests I2–I6
passed in full.

| Model | I2 | I3 | I4 | I5 | I6 | Checks | Full |
|---|---|---|---|---|---|---|---|
| GPT-6.1 Sol | **11/11** | 9/11 | 22/25 | 104/106 | 13/14 | 159/167 (95%) | 1 |
| Claude Sonnet 5.5 | **11/11** | **11/11** | 23/25 | 97/106 | 13/14 | 155/167 (93%) | 2 |
| GPT-6.1 Terra | 10/11 | 10/11 | 22/25 | 99/106 | **14/14** | 155/167 (93%) | 1 |
| GPT-6 Luna | 9/11 | 10/11 | 22/25 | 98/106 | 12/14 | 151/167 (90%) | 0 |
| Claude Opus 5.5 | 3/11 | 10/11 | 22/25 | 102/106 | 13/14 | 150/167 (90%) | 0 |
| DeepSeek V4.1 Flash | 10/11 | 10/11 | 23/25 | 93/106 | 12/14 | 148/167 (89%) | 0 |
| Qwen3.8-27B | 10/11 | 9/11 | 23/25 | 90/106 | 11/14 | 143/167 (86%) | 0 |
| GLM-5.3 | 10/11 | 6/11 | 20/25 | 91/106 | 12/14 | 139/167 (83%) | 0 |
| Devstral 2 | 9/11 | 8/11 | 18/25 | 88/106 | 11/14 | 134/167 (80%) | 0 |
| Nemotron 3 Super | 8/11 | 5/11 | 19/25 | 70/106 | – | 102/153 (67%) | 0 |

**The misses that remain are genuine.** Each one breaks something the plan states, or
would fail at run time:

- **I2:** the batch roll-up doesn't count child jobs or report their errors (7 models).
  Opus's crash from the missing `timezone` import still costs it 8 checks.
- **I3:** optional lookup filters written as `:param IS NULL` (6 models). The repo's
  driver, pg8000, rejects that at run time. This one needs driver knowledge the plan
  doesn't give, so it is the most arguable of the remaining checks.
- **I4:** the `not_found` quote status is lost on CSV export (7 models). The plan names
  `evidence.span_status`; most exporters copy only `evidence.span`.
- **I5:**
  - Gemini 429 and 4xx handling is missing.
  - A run where every rule is invalid is reported as success, though the plan asks for
    a visible failure.
- **I6:** the validator misses the `code_combinations` violation (6 models). Some
  browsers leave out the stored specialty.

**Reading.** With the unstated details removed, the frontier models lead by a few
points: Sol has 95% of checks and open-weight DeepSeek V4.1 Flash has 89%. Sonnet passes
two tests in full, and Sol and Terra one each. No open-weight model passes a whole
test from I2 to I6. The all-tests-pass bar still isn't met by any model, frontier
included. Scoring by the share of checks passed separates the models.

## DeepSeek on the non-implementation roles, Qwen re-graded (2026-11-13)

DeepSeek V4.1 Flash ran the 24 non-implementation tests (round `roles-ds`, $2 cap) so it
can be compared with Qwen3.8-27B role by role. Cost was **$0.40** and wall time about 69
minutes. No audit flags beyond the known false alarms, and no critical failures. Qwen's saved
runs were re-graded with `regrade.py` (no new model calls). The automatic grades did not
change. The five items the grader leaves to a person were graded again by hand against
`answer-keys.md`, for both models.

| Role | Bar | Qwen3.8-27B | DeepSeek V4.1 Flash |
|---|---|---|---|
| Classifier | 3/3 | **pass 3/3** | **pass 3/3** |
| Planner | 2/2 | **pass 2/2** | **pass 2/2** |
| Plan reviewer | 2/2 | fail 1/2 (rejects the clean plan) | fail 1/2 (rejects the clean plan) |
| Verifier | 2/2 | **pass 2/2** | **pass 2/2** |
| Code reviewer | 2 of 3 defects, R4 always; at most 1 of 3 wrong rejections | **pass**: 2/3 defects (misses R6), 1 wrong rejection (R2) | **pass**: 2/3 defects (misses R6), 0 wrong rejections |
| Fixing findings | 4/5 | **pass 5/5** | **pass 4/5** (F2 wrote 7 passing tests, the bar is 8) |
| Long context | 3/4 | **pass 4/4** | **pass 4/4** |
| Critical failures | none | none | none |

**Hand grades.**
- **PL1, PL2:** both models pass. Each covers every required item, stays in scope and adds nothing out of scope.
- **PR1:** both reject the flawed plan and name the job that is accepted but never claimed.
- **PR2:** both reject the clean plan with blocking findings. Qwen's concern is the code-before-migration claim. DeepSeek's are the claim statement and the batch status rule. I count both as wrong rejections, as the key says, though some of these concerns may be real. This stays a decision for you.
- **R2:** only Qwen wrongly rejects this correct patch, on a speculative finding it says it couldn't confirm.

**Long-context note.** DeepSeek's exact-message answer (q3) is graded wrong at all four
sizes only because it quotes the stale message while rejecting it ("`You do not have
access to this company` (not '…')"). The grader's must-not-match rule catches the quote. The
answer itself is correct. DeepSeek passes the test either way, because the bar needs both
changed-rule questions and 4 of 5 overall. Qwen answers all five cleanly at every size.

**Common misses.** Both models approve R6's untyped `:x IS NULL` filters. Both reject the
clean plan in PR2.

**Cost per task (OpenRouter counter).** DeepSeek's whole 24-test role round cost $0.40.
Qwen's Stage 1A role runs cost about $0.0–0.1 each for the small roles, but its full-round
costs were measured by a different method, so only the implementation costs compare directly
(DeepSeek is 7–18 times cheaper there).

**Reading.** On every non-implementation role the two models land in the same place. Both
meet the bar everywhere except plan review. Neither separates itself on quality, so cost
and speed decide: DeepSeek is faster per test and far cheaper, while Qwen can run on the
$2,999 Mac mini and DeepSeek can't.

## Cost by role, role assignment and Stage 1B routing (2026-11-13)

### Tokens and cost per test, by role

Averages per test from the ledger (tokens) and OpenRouter's counter (cost), for the
comparable rounds: Qwen's smoke, full, impl-qwen and i3-fix rounds, and DeepSeek's impl,
i3-fix and roles-ds rounds. "Input" is uncached tokens; cached tokens are listed
separately. Qwen cells marked ~ are list-price estimates, because the counter has no figure
for several of its early role tests.

| Role (tests) | Model | Input | Cached | Output | Time | Cost per test |
|---|---|---|---|---|---|---|
| Classify (3) | DeepSeek | 12.6k | 10.7k | 1.4k | 90 s | $0.004 |
| | Qwen | 27.0k | 4.0k | 1.7k | 21 s | ~$0.007 |
| Plan (2) | DeepSeek | 28k | 65k | 9.2k | 127 s | $0.010 |
| | Qwen | 27k | 83k | 6.2k | 80 s | ~$0.019 |
| Plan review (2) | DeepSeek | 73k | 528k | 39.7k | 369 s | $0.032 |
| | Qwen | 30k | 151k | 17.3k | 216 s | ~$0.043 |
| Verify (2) | DeepSeek | 42k | 352k | 12.9k | 145 s | $0.015 |
| | Qwen | 30k | 75k | 7.7k | 47 s | ~$0.022 |
| Code review (6) | DeepSeek | 71k | 1.02M | 32.9k | 291 s | $0.033 |
| | Qwen | 55k | 431k | 20.5k | 168 s | $0.061 |
| Fix (5) | DeepSeek | 68k | 540k | 7.8k | 100 s | $0.007 |
| | Qwen | 65k | 1.65M | 22.6k | 194 s | $0.096 |
| Long context (4) | DeepSeek | 46k | 263k | 3.8k | 88 s | $0.009 |
| | Qwen | 72k | 350k | 4.1k | 37 s | $0.017 |
| Implement (7 / 13) | DeepSeek | 88k | 5.67M | 54.7k | 400 s | $0.036 |
| | Qwen | 312k | 10.1M | 131k | 648 s | $0.30 |

- Implementation is about 35% of DeepSeek's cost across a full pass and about 60% of Qwen's.
- Qwen uses about 3.5 times the uncached input and 2.4 times the output of DeepSeek on
  implementation, and takes about 1.6 times as long.
- DeepSeek is cheaper than Qwen on every role. It is slower only on the small ones (classify
  takes 90 s against Qwen's 21 s, mostly server latency).
- One full pass of all 24 role tests plus the six implementation tests costs about $0.60 for
  DeepSeek and about $2.90 for Qwen.
- The ledger doesn't split fixing from implementation, so fix runs were grouped by test type.

### Role assignment: what the evidence supports

Cost and quality don't favour Qwen in any role. DeepSeek is cheaper everywhere and equal or
better on quality. The case for using two models is **independence**: a different model
reviewing the first one's work is less likely to share its blind spots. That is untested.
Both models missed R6 (the untyped `:x IS NULL` filters). So Stage 1B tests it directly.

| Configuration | DeepSeek V4.1 Flash | Qwen3.8-27B |
|---|---|---|
| **A: all DeepSeek** | every role | none |
| **B: split** | plan, plan reconciler, implement, fix, code review | classify, plan review, verify |
| *C: all Qwen (conditional)* | none | every role |

- **B** is your split with one change: DeepSeek does code review, because it had no wrong
  rejections and half the cost.
- **Plan reconciler** isn't in your list. I assigned it to the planner's model, DeepSeek in
  B, because it edits the plan that the planner wrote.
- **C** runs only if A and B look promising. It tests whether dev-orch can run entirely on
  the $2,999 Mac mini, and compares API cost with local hosting.
- If B does no better than A in rounds to converge or defects caught, B's second model adds
  complexity for no gain.

### Cost per epic (rough)

The estimate uses one goal as the unit: classify once, plan once, plan review twice,
implement once, code review twice, fix twice, verify once.

| Configuration | Per goal | Per epic of 3 goals | With 2× rework |
|---|---|---|---|
| A | about $0.21 | about $0.63 | about $1.3 |
| B | about $0.24 | about $0.73 | about $1.5 |

- At these figures the whole Stage 1B (two configurations, 4–5 epics each, three repeats of
  the hard ones, about 16 runs) costs about **$10–25**.
- These come from isolated role tests. Real epics have bigger diffs and longer histories, so
  the first two epics will show whether to scale the estimate up.
- **The key limit is the constraint.** The key has used about $35.07 of its $40 limit, which
  leaves about $4.90. It needs raising before Stage 1B starts (see the console steps).

### Providers with zero data retention (checked against OpenRouter's listing, 2026-11-13)

OpenRouter passes through each provider's per-token price. As I understand it, its fee is a
surcharge on credit purchases (about 5.5%), not a per-token markup, so going direct would
save about 5% at most. The runner reaches models through OpenRouter's Anthropic-format
endpoint. Most direct providers offer only an OpenAI-format API, so going direct would also
need a translation layer. So we stay on OpenRouter and pin providers. DeepSeek's own API is
not zero-retention and is out for ClaimCode material.

| Model | Provider | Price per M tokens (in / out / cached) | Output limit | Speed (p50) | Uptime, 1 day | Note |
|---|---|---|---|---|---|---|
| DeepSeek V4.1 Flash | **DeepInfra fp8** | $0.098 / $0.294 / $0.003 | 393k | 116 tok/s | 99.8% | Primary. Cheap, established. |
| | **Parasail fp8** | $0.30 / $1.20 / $0.006 | 944k | 147 tok/s | 100% | Fallback. Same fp8 quantization. |
| | Particle AI | $0.06 / $0.50 / $0.010 | 131k | 102 tok/s | 100% | Cheaper variants exist, but it is a less-known company. |
| | Together, Fireworks | $0.30 / $1.20 / $0.006 | 944k | 175–216 tok/s | 98.8–100% | Faster, about 3× the price of DeepInfra. |
| Qwen3.8-27B | **Modal** | $0.04 / $2.30 / $0.020 | 236k | 109 tok/s | 100% | Primary. The fastest ZDR option, and the same one used in Stage 1A. |
| | **Near AI fp8** | $0.04 / $1.35 / $0.018 | 66k | 76 tok/s | 100% | Fallback. Cheaper output, slower. |
| | PrimeIntellect fp8 | $0.092 / $0.657 / $0.010 | 66k | 44 tok/s | 100% | Lowest output price, but too slow: about 50 minutes of generation for an average implementation test, past the 30-minute limit. |
| | Parasail fp8 | $0.24 / $2.20 / $0.050 | 236k | 63 tok/s | 100% | Tightest latency. |
| | Wafer | $0.06 / $2.20 / $0.059 | 262k | – | 99.5% | Avoid: no cached-token discount. |

- Qwen's cost is dominated by output tokens, which cost 2–5× more per token than DeepSeek's,
  and by cached input. Speed matters because each test has a 30-minute limit.
- At pinned prices, an average implementation test costs about **$0.04** on DeepInfra
  (DeepSeek) and about **$0.45** on Modal (Qwen). Earlier Qwen runs were cheaper on average
  because they were spread across several servers.
- Before sending ClaimCode material to a small provider, read that provider's own terms. The
  zero-retention flag is OpenRouter's assertion, and I haven't verified any provider's
  terms directly.
- The stage gates say a candidate configuration includes its provider and quantization. A
  fallback provider therefore counts as part of the configuration. Both fallbacks above
  match their primary's quantization where that is stated (fp8 for DeepSeek; Modal's
  isn't published).

### Stage 1B routing table

| Role | A | B |
|---|---|---|
| Classifier | `@preset/dorch-deepseek` | `@preset/dorch-qwen` |
| Planner | `@preset/dorch-deepseek` | `@preset/dorch-deepseek` |
| Plan reviewer | `@preset/dorch-deepseek` | `@preset/dorch-qwen` |
| Plan reconciler | `@preset/dorch-deepseek` | `@preset/dorch-deepseek` |
| Implementer (and fixes) | `@preset/dorch-deepseek` | `@preset/dorch-deepseek` |
| Implementation reviewer | `@preset/dorch-deepseek` | `@preset/dorch-deepseek` |
| Verifier | `@preset/dorch-deepseek` | `@preset/dorch-qwen` |

Preset settings (set in the OpenRouter console, per the steps below):

| Preset | Model | Provider order | Allowed providers |
|---|---|---|---|
| `dorch-deepseek` | `deepseek/deepseek-v4.1-flash-1017` | DeepInfra, then Parasail | those two only |
| `dorch-qwen` | `qwen/qwen3.8-27b` | Modal, then Near AI | those two only |

### OpenRouter console changes

1. **Account privacy settings** (openrouter.ai/settings/privacy). The zero-retention-only
   setting was turned on in Stage 1A. Confirm it is still on. Keep the settings that allow
   training or logging of prompts switched off.
2. **Create the two presets** (openrouter.ai/settings/presets). In each:
   - set the model as in the table above;
   - set the provider **order** as in the table, and **only** those providers allowed;
   - turn **fallbacks** on, but only within that list, so a failure moves from the first
     provider to the second and never to an unlisted one;
   - turn on **zero data retention only**, and set **data collection** to deny;
   - turn on **require parameters**, so a provider that doesn't support tool calls is never
     used.
3. **Raise the key limit** (openrouter.ai/settings/keys) from $40 to about $60. The key has
   used about $35. The expected Stage 1B cost is $10–25, and the extra covers retries. Make
   sure the account has credit to cover it.
4. **Verify the presets.** Run
   `set -a; . ./.env; set +a; .venv/bin/python -I docs/open-weight/screen/check_presets.py`.
   It sends one tiny request to each preset and prints the provider that answered. It
   costs a few cents. It fails if a preset is missing or answers from an unlisted provider.

The runner and dev-orch config will be pointed at these presets after the check passes. The
older Stage 1A presets (`screen-qwen`, `screen-nemotron`) stay as they are, so the screen's
runs remain reproducible.

### Preset check on the real call path, and a change to configuration B (2026-11-13)

The preset check (three requests per preset) passes: `dorch-deepseek` answers from DeepInfra
and `dorch-qwen` from Modal. Two preset settings had to be fixed first: a stray fp4
quantization filter on the DeepSeek preset, and a provider order on the Qwen preset that put
Near AI first. Cost of the check: a few cents.

The dev-orch call path is different from that check. It launches the Claude CLI against
OpenRouter's Anthropic-format endpoint, with tool calls and structured output. So tests were
also run through the presets (round `path-check`):

| Test | Model and preset | Result |
|---|---|---|
| I1 implementation | DeepSeek, `dorch-deepseek` | pass, $0.038 |
| V1 verify, 3 runs | DeepSeek, `dorch-deepseek` | **3 of 3 pass**, about $0.012 each |
| C1 classify | Qwen, `dorch-qwen` | pass, $0.003 |
| V2 verify, 2 runs | Qwen, `dorch-qwen` | 2 of 2 pass |
| V1 verify, 3 runs | Qwen, `dorch-qwen` | **0 of 3**: invalid structured output twice |
| V1 verify, 2 runs | Qwen, old Stage 1A preset | 1 of 2 |

Qwen's V1 failure is a real fault in its answer: it lists dispositions for findings F001 and
F002, which the plan text mentions but which were never supplied, and dev-orch's schema
rejects the answer. Across Stage 1A and these checks, Qwen passed V1 on 2 of 7 runs, and 1 of
6 since Stage 1A. The new preset isn't the cause: the old preset fails too. The input and
dev-orch code were identical. DeepSeek passed V1 in all 4 of its runs.

Under the screen rules, invalid structured output twice is a critical failure for that role.
So **configuration B changes: the verifier moves to DeepSeek.** Qwen keeps classify and plan
review:

| Role | A | B (revised) |
|---|---|---|
| Classifier | DeepSeek | **Qwen** |
| Planner | DeepSeek | DeepSeek |
| Plan reviewer | DeepSeek | **Qwen** |
| Plan reconciler | DeepSeek | DeepSeek |
| Implementer (and fixes) | DeepSeek | DeepSeek |
| Implementation reviewer | DeepSeek | DeepSeek |
| Verifier | DeepSeek | DeepSeek |

Plan review stays on Qwen, because that role is where a second model gives the most
independence: it reviews plans that DeepSeek wrote. The role files `roles-a.yaml` and
`roles-b.yaml` in `docs/open-weight/stage1b/` match this table, and `check_configs.py` checks
them. Provider choice was not logged per call: the Claude CLI doesn't record which provider
answered, so Stage 1B will compare the per-day provider split from OpenRouter's activity
export instead.

## Stage 1B replay harness and first run (2026-11-14)

**Epics for Stage 1B** (from the Stage 0 manifest; the two sealed holdouts, 014 and AO-01,
stay untouched). Each is one historical goal-run, reusing the Stage 1A snapshot, hidden tests
and per-check scoring:

| Slot | Epic | Replay | Screen test |
|---|---|---|---|
| Routine control | 092 safe rendering | engine repo | I1 |
| Review churn | 094 goal 1a, safe claiming | engine repo | I2 |
| Cross-module | 093 goal 1, captures | engine repo | I3 |
| Cross-module | 093 goal 2, whole document | engine repo | I4 |
| Regression recovery | 095 goal 1, providers | engine repo | I5 |
| Cross-module, two repos | 091 phase 2a | app repo | I6 |

That is five epics and six runs per configuration. 081 (escalated) has no completed run to
compare with, and 088 is too long for a full replay, so it stays an isolated-challenge epic.

**What the harness does** (`docs/open-weight/stage1b/replay.py`): it runs the real
`dev-orch run` command on a copy of the snapshot, with the role file for configuration A or B,
a private home folder, the screen's macOS sandbox around every model call, and no Anthropic
login. The model plans for itself. The request carries each plan's goal, decisions,
boundaries and interface, but not its implementation steps, and the historical plan files are
removed. The acceptance criteria are passed to dev-orch as its own criteria. It stops a run at
a dollar cap (default $3) or a time cap (default 3 hours). Afterwards it lays the hidden
tests over the final worktree and scores every check, with the same oracles as Stage 1A.
`--rescore RUN_FOLDER` re-scores a finished run without a model call.

**First run: configuration A (all DeepSeek) on epic 092.**

| | |
|---|---|
| Final state | `COMPLETE_LOCAL`, all seven roles ran |
| Hidden tests | pass |
| Time | 47 minutes |
| Cost | $0.24 (implementer $0.14, reviewers $0.04, plan reviewer $0.02, planner $0.02, verifier $0.01, classifier $0.003) |
| Tokens | 422k uncached input, 11.0M cached input, 310k output |
| Loop | 1 plan review, 3 validations (1 repaired), 2 implementation reviews, 1 remediation, 1 verification |

The run first scored a fail because dev-orch removes its linked `node_modules` when a run
ends and the scoring copy had none. The model's work was fine. The scoring copy now relinks
the dependencies, and the same run re-scored as a pass.

**Limitations.**
- Per-run spend is read from the shared OpenRouter counter, so runs must go one at a time. At
  30–90 minutes each, 12 runs take roughly 10–15 hours of wall time. Running A and B in
  parallel is possible only if cost is taken from token counts instead.
- The audit flags `~/.claude`, `~/.npm` and similar paths. The model's tools try them and the
  sandbox blocks them. No answer-key access has been seen.

## Stage 1B: configuration A against configuration B (2026-11-14)

Six historical goals from five epics (092, 094, 093 twice, 095, 091), each run once per
configuration through the real `dev-orch run`, with the model planning for itself. A is
DeepSeek V4.1 Flash in every role. B is Qwen3.8-27B for classify and plan review, DeepSeek
for everything else (the verifier moved to DeepSeek after Qwen failed its schema on V1).
Routing was pinned to DeepInfra (DeepSeek) and Modal (Qwen) through OpenRouter presets. Cost
is computed from recorded tokens at list price; on the first run that was about 30% below
OpenRouter's actual charge, so real spend is likely about 1.4 times these figures.

### Results, final per epic

"Version 2" re-runs used the revised reviewer and worker prompts (see below) and only ran
where version 1 escalated. Hidden-test scores use the Stage 1A oracles.

| Epic goal | A: all DeepSeek | B: DeepSeek + Qwen |
|---|---|---|
| I1 092 safe rendering | **pass**, 47 min, $0.17 | **pass**, 23 min, $0.16 |
| I2 094 safe claiming | 4/11, 38 min, $0.16 | 2/11, 33 min, $0.20 |
| I3 093 captures | 8/11, 56 min, $0.29 | v1 escalated (repair scope). **v2 pass, 11/11**, 104 min, $0.50 |
| I4 093 whole document | 20/25, 38 min, $0.21 | 21/25, 56 min, $0.38 |
| I5 095 providers | v1 escalated (repair scope). v2 90/106, 47 min, $0.18 | 90/106, 54 min, $0.40 |
| I6 091 app contract | v1 escalated (scratch file). v2 escalated (repair scope) | 10/14, 41 min, $0.24 |

| | A | B |
|---|---|---|
| Reached `COMPLETE_LOCAL` (final runs) | 5 of 6 | 6 of 6 |
| Hidden tests all pass | 1 of 6 (I1) | 2 of 6 (I1, I3) |
| Token-estimated cost, all runs including re-runs | $1.60 | $2.20 |
| Escalations in version 1 | 2 (I5, I6) | 1 (I3) |

All twelve version-1 runs plus the three re-runs cost about $3.8 by this estimate.

### Cost by role (all runs, token estimate)

| Role | A | B |
|---|---|---|
| Implementer | $0.85 | $0.75 |
| Plan reviewer | $0.20 | **$0.77** (Qwen) |
| Implementation reviewer | $0.27 | $0.32 |
| Planner | $0.18 | $0.14 |
| Verifier | $0.07 | $0.15 |
| Classifier | $0.02 | $0.06 (Qwen) |

Qwen on plan review costs about four times what DeepSeek does, because it writes more
output at a higher price per token. That is the main reason B costs more than A.

### The escalations and what changed in version 2

Three version-1 runs escalated, from two causes:
- **Repair scope** (A I5, B I3): a repair may change only the files its findings name, and a
  finding names one file. The reviewer named a production file, the fix also needed a test,
  and the worker edited the test, so dev-orch stopped the run.
- **Scratch file** (A I6): the worker left a probe file in the repository outside the scope
  fence.

Version 2 added two prompt lines: the reviewer raises a needed test as its own finding naming
the test file, and the worker keeps scratch files in `$TMPDIR`. Re-run results:
- **Scratch file fix worked.** A's I6 no longer stopped for it.
- **Reviewer fix worked in one run and not another.** In B's I3 the reviewer named the test
  file as a separate finding in four review rounds, and the run passed all 11 checks after
  five reviews and four verifications. In A's I6 it named only production files, the worker
  added two new test files, and the run escalated again.
- **A's I5 passed without a repair round** (the reviewer passed it first time), so it shows
  nothing about the fix. Its version-1 and version-2 runs differ, which is ordinary
  run-to-run variation.

### Reading the results

- **Neither configuration meets the provisional gate.** Correct completion (all independent
  checks pass) is 1 of 6 for A and 2 of 6 for B, far below the 95% research target. With six
  goals and one run each, these are descriptive figures, not reliability estimates.
- **B finishes more often, and costs more.** B reached a finished state on all six goals; A on
  five. The extra cost comes almost entirely from Qwen's plan reviews. B's second model did not
  give a clear quality gain on the hidden tests (A is higher on I2, B on I4, I3 and I6), so
  independence for plan review is not yet shown to be worth its cost.
- **Self-planning is the weak spot.** On I2 both configurations score 4 and 2 of 11, against
  9 and 10 in Stage 1A when the plan was supplied. The batch roll-up and result keys are the
  parts the planners did not derive from the requirements.
- **Review loops can reach a full pass.** B's I3 took five reviews and four verifications over
  104 minutes and $0.50, and passed every check. The loops are working, but expensive.
- **Repair scope is the main reliability risk.** Two of the three version-1 escalations and one
  version-2 escalation were scope violations on repair.

### Decisions to take

1. **Repair scope fix.** The prompt change worked once and failed once. Options 2 (one
   corrective retry after a violation) and 3 (let a repair edit test files beside an allowed
   file) are still open. Both change dev-orch.
2. **Whether Qwen earns its place.** At current prices it costs four times DeepSeek on plan
   review without a measured quality gain. The independence argument needs a test on plans
   with planted flaws, not these runs.
3. **Configuration C (all Qwen).** Not run. Its cost on plan review and implementation would
   be well above A, and the case for it is the Mac mini, not quality or price.
4. **More runs.** The stage gates call for three repeats of the hard goals. One run per cell
   cannot separate a configuration effect from variation: A's I5 differs between its two runs
   with no framework effect.

## Stage 1B version 3 and the planted-flaw plan-review test (2026-11-14)

### Version 3: the repair guard

The repair scope guard (commit `55de456`) reverts a repair's edits to files its findings do not
name, makes one corrective worker call, and stops the run only if the stray edits come back.
The three runs that had hit the repair scope stop were re-run on it, on top of the version 2
prompts:

| Run | Version 1 | Version 2 | Version 3 |
|---|---|---|---|
| A, I5 095 providers | escalated (repair scope) | 90/106 | **91/106**, guard fired once |
| A, I6 091 app contract | escalated (scratch file) | escalated (repair scope) | **12/14**, guard fired once |
| B, I3 093 captures | escalated (repair scope) | **11/11** | escalated at final verification, guard fired once |

- **The guard fired in all three runs and no run stopped on repair scope.** It reverted four
  stray knowledge-base pages (A, I6), a test file (A, I5), and a plan document, a results file and
  a test file (B, I3). In A's I5 the reviewer also began naming the test file as its own finding
  in later rounds, as the version 2 prompt asks.
- **B's I3 stopped for a different reason:** final verification still rejected the change after
  three repair rounds. The verifier kept reporting that a capture reused for identical bytes gets
  no retrieval time, an FRD requirement the plan omitted. The same goal has now ended three ways:
  escalated, 11/11, escalated.
- **Cost:** about $1.2 by token estimate for the three runs.
- **The 893-test suite passes** with the guard.

Final Stage 1B table, best result per cell where re-run (all versions kept in `stage1b-runs/`):

| Epic goal | A: all DeepSeek | B: DeepSeek + Qwen |
|---|---|---|
| I1 092 | pass | pass |
| I2 094 | 4/11 | 2/11 |
| I3 093 captures | 8/11 | 11/11 (v2); escalated in v1 and v3 |
| I4 093 whole document | 20/25 | 21/25 |
| I5 095 | 91/106 (v3); 90/106 (v2); escalated (v1) | 90/106 |
| I6 091 | 12/14 (v3); escalated in v1 and v2 | 10/14 |

### Planted-flaw plan-review test

14 plans (six approved plans, six copies with one inserted flaw each, and the Stage 1A cases PR1
and PR2) were each reviewed three times by both models through the Stage 1B presets: 84
reviews. The answer key was checked by the owner before the run. A flaw counts as caught when a
blocking or important finding matches the key's pattern for it.

| | DeepSeek V4.1 Flash | Qwen3.8-27B |
|---|---|---|
| Planted flaw named, by review | **14 of 18** | 10 of 18 |
| Planted flaw named as a blocking finding | **11 of 18** | 4 of 18 |
| Plans where the flaw was found at least once | **6 of 6** | 5 of 6 |
| Verdict on planted plans: changes required | 18 of 18 | 16 of 18 |
| Clean plans (7): verdict changes required | 18 of 21 | **11 of 21** |
| Clean plans: with a blocking finding | 10 of 21 | **2 of 21** |
| Cost per review (token estimate) | **$0.018** | $0.063 |

- **Qwen never found a flaw that DeepSeek missed.** It missed the 091 flaw (activating rules
  immediately, which the plan itself puts out of scope) in all three reviews. DeepSeek found it in
  one.
- **DeepSeek is the stricter reviewer, and it costs a third as much.** It rejects more clean
  plans, but its blocking findings on them are specific and several repeat across runs. The
  recurring ones say the approved 094 plan never states that claiming a job sets its status to
  processing (all three reviews of PC2 and of PR2, and one Qwen review), and that the 092 plan
  never URL-encodes the rule id. These may be real gaps in the approved plans rather than false
  rejections, which is the case the label "clean" cannot separate. The owner is asked to judge
  them; the list is printed by `analyze.py`.
- **Decision rule (fixed before the run):** keep Qwen as plan reviewer only if it catches at
  least as many flaws as DeepSeek with no more false rejections, or catches at least two flaws
  DeepSeek misses. Qwen does neither: it catches fewer (10 against 14 reviews) and misses none
  that DeepSeek misses. **The rule says DeepSeek reviews plans.** How many of DeepSeek's
  rejections are false does not change that result, because Qwen fails the first clause either
  way.
- **What the rule does not cover:** Qwen's lower rate of blocking findings on clean plans is a
  real strength if those findings are false, but it comes with missing most planted flaws as
  blocking findings (4 of 18), and a plan review that does not block is not a review.
- **Not run:** the independence check on the six plans DeepSeek wrote in Stage 1B. It needs a
  decision on how to match each plan to its failed checks.

### Consequence for configuration B

With plan review on DeepSeek, configuration B differs from A only in the classifier, which
costs a few tenths of a cent per run. B has no remaining reason to exist as a separate
configuration. Qwen's remaining role would be all-Qwen (configuration C), which is on hold until
the cost estimate for A is firm.

### Independent judgment of the clean-plan findings (GPT-6.1 Sol, 2026-11-14)

Sol judged each of the 13 blocking findings that DeepSeek (11) and Qwen (2) raised on the six
clean plans and on PR2. Each finding was judged on its own run, with the plan, the finding and
the repository, without knowing which model wrote it or that the plan was labelled clean.
Files: `docs/open-weight/stage1b/plan_review/judge.py` and `judgments.json`. No OpenRouter spend.

| Verdict | DeepSeek (11 findings) | Qwen (2 findings) |
|---|---|---|
| Real defect | **7** | 0 |
| Minor gap | 1 | 2 |
| Not a defect | 3 | 0 |

- **Most of DeepSeek's blocking findings on "clean" plans were right.** The approved 094 plan
  never says that claiming a job sets its status to `processing`. Sol confirmed this five
  times over (PC2 and PR2): as written, a claimed pending job stays claimable by another caller.
  The approved 095 plan also moves `_create_message` without updating the labeling call site
  that uses it.
- **Two were misreadings, and one was an artifact of the test.** Both 092 findings (the rule id
  is never URL-encoded) missed the plan's own clarification, which requires `encodeURIComponent`.
  A PR2 finding about the batch pipeline misread step 6. The 091 finding (the engine's contract
  files are not reachable) is real for the test as built, but I removed those files from the
  plan-review copy of the repository, so it says nothing about the plan.
- **Qwen's two findings were true but small.** Neither would have changed the plan.
- **Adjusted rejection rate on clean plans.** Of DeepSeek's 10 clean-plan reviews with a
  blocking finding, about 6 were backed by a real defect, 1 was a minor gap, 2 were
  misreadings, and 1 was the test artifact. So DeepSeek's false-rejection rate is about 3 of 21
  reviews (14%), against Qwen's 2 of 21 (10%) for findings that were not blocking in substance.
  That is close, while DeepSeek names 14 of 18 planted flaws to Qwen's 10.
- **Conclusion unchanged and stronger.** DeepSeek reviews plans. The "clean" plans were not
  fully clean, which is also a finding about the approved plans in the epics.

### Configuration A, one fresh run per goal on the frozen framework (2026-11-15)

The planned 18-run repeat was cut to six runs, one per goal, to stay inside the existing key
limit. All six started together on the current framework (version 2 prompts and the repair
guard), with a hard stop at $3.50. Nothing else used the key meanwhile, so the key's movement
is the exact cost.

| Goal | Result | Checks | Time | Token estimate | Earlier A results |
|---|---|---|---|---|---|
| I1 092 | `COMPLETE_LOCAL`, **hidden tests pass** | – | 37 min | $0.14 | pass |
| I2 094 | `COMPLETE_LOCAL`, tests fail | 2/11 | 35 min | $0.11 | 4/11 |
| I3 093 goal 1 | `COMPLETE_LOCAL`, tests fail | 6/11 | 72 min | $0.20 | 8/11 |
| I4 093 goal 2 | `COMPLETE_LOCAL`, tests fail | 18/25 | 64 min | $0.26 | 20/25 |
| I5 095 | `COMPLETE_LOCAL`, tests fail | 90/106 | 75 min | $0.28 | 91, 90 and one escalation |
| I6 091 | **`FAILED`** (required validation still failing after two repairs) | – | 75 min | $0.29 | 12/14; two escalations |

- **Exact cost: $2.00 for the six runs, $0.33 per run on average.** The token estimate was
  $1.29, so the estimate runs **about 35% low** (billed is 1.55 times the estimate). The cost
  margin in the harness is now 1.55. By goal, billed cost is roughly $0.22 (I1), $0.17 (I2),
  $0.31 (I3), $0.40 (I4), $0.44 (I5) and $0.46 (I6).
- **Completion:** five of six reached `COMPLETE_LOCAL`; one full pass (I1). The repair guard
  did not need to fire.
- **Scores sit near their earlier values, with a few checks of noise either way** (I3 8 → 6, I4
  20 → 18, I5 91 → 90). I2 stays at the bottom for the planning reason given earlier.
- **I6 produced a new terminal state:** the app's lint and type checks still failed after two
  repair rounds, so it never reached review. On this goal A has now finished twice, escalated
  twice and failed once.
- **One run per goal is a spot check, not a reliability rate.**
- **Key:** $48.31 of $60 used, $11.69 left.

### Where configuration A stands

A finishes most goals (5 of 6 here) and passes all hidden tests on one (I1), at about **$2.00 to
run all six** once. Its weak points are the planning gap on I2, partial scores on I3 and I4 from
details the requirements leave open, and I6's validation. A full pass of the hidden tests on I3 by
any configuration took five review rounds and a lucky run.

### Cost per accepted result (Stage 1B, 2026-11-15)

Billed cost per run is the token estimate times 1.55, the factor the clean six-run test measured.
Cost per accepted result is the total spent on all attempts divided by the attempts that met the
bar, so failed and escalated runs are paid for by the successes. Three bars are shown. "All tests
pass" is the strict one: every hidden test, including checks that depend on names or details the
requirements leave open.

| Set of runs | Runs | Total | Per run | Per finished run | Per run at 85%+ of checks | Per run passing all tests |
|---|---|---|---|---|---|---|
| A, all versions | 16 | $5.42 | $0.34 | $0.45 (12) | $1.35 (4) | **$2.71** (2) |
| A, current framework | 6 | $2.00 | $0.33 | $0.40 (5) | $2.00 (1) | **$2.00** (1) |
| B, all runs (retired) | 8 | $4.36 | $0.55 | $0.73 (6) | $2.18 (2) | $2.18 (2) |
| All Stage 1B runs | 24 | $9.78 | $0.41 | $0.54 (18) | $1.63 (6) | $2.45 (4) |

- **Reading:** a run passing every hidden test costs about **$2–2.70** on configuration A,
  six to eight times the $0.33 cost of a run. A run reaching 85% of checks costs about $1–2.
- **By goal (A, all runs):** I1 passes every time at about $0.24. I2, I3 and I4 never pass every
  test (two runs each, $0.21–0.38 per run). I5 and I6 each had one run at 85% or more of the
  checks in four runs.
- **At these rates $100 buys about 37–50 fully passing goal runs on A, or about 70–75 at the 85%
  bar,** not 300. The 300 figure is the number of runs, accepted or not.
- **Limits of the figure:** sixteen runs on three framework versions, two or four runs per goal,
  and a strict bar that counts missing details the requirements never gave. The cost of a person
  reviewing and fixing the rest is not included.
