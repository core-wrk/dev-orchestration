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
