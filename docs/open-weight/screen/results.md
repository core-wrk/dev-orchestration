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

## Step 6: full round (in progress, 2026-11-12)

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
