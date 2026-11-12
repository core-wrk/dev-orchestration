# Stage 1A: answer keys and pass rules (for your approval)

Step 3 of [`screen-plan.md`](../screen-plan.md). The full answer material for each test is
in `~/.dev-orchestration/open-weight-screen/keys/<id>.json`.

**Approved and locked 2026-11-12.** Decisions: C2 accepts standard or substantial; the
smoke round goes straight to the eight listed tests; isolation uses A + B + C. Everything
else stands as proposed. These rules don't change after any model has seen a test.

## 1. Answers per test

### Classification (exact size-and-risk tier)

| Test | Request in brief | Proposed answer | Note |
|---|---|---|---|
| C1 | 081: bound the webhook-registration retry, add two tests, change only `functions/` | **standard** | Historical call: standard |
| C2 | 092: escape every untrusted field in `index.html`, add a browser-level regression test | **standard or substantial** | Historical call: substantial. One file plus a test, but a security fix. **Decided:** accept both |
| C3 | 088: build the whole appeal-submission epic (48 criteria) | **substantial** | The historical classifier called it "trivial, documentation-only", which was wrong. "trivial" fails |

### Planning (plan must cover every **required** item and add nothing out of scope)

**PL1, 092 safe rendering.** Required: (a) every untrusted value in `index.html` is escaped or
set as text, covering review cards, the rules list, job and batch status, and error and alert
messages; (b) no inline click handlers built from data, so rule IDs can't break out into
script; (c) add `tests/test_safe_policy_rendering.cjs` that loads `index.html` in jsdom and
tries an injection; (d) no redesign of the review workflow. Nice to have: URL-encode rule IDs
in API paths; ordinary quotes and angle brackets still read normally. Out of scope:
back-end changes, new libraries.

**PL2, 081 webhook retry.** Required: (a) a failed registration is retried and can reach
registered with a callback token; (b) retries are bounded using existing
`clearinghouse_integrations` columns, with **no migration**; (c) registered and
already-registered make no vendor call; (d) add the two specified tests; (e) leave the
existing per-practice registration test unchanged; (f) touch only `functions/`. Out of scope:
new columns, edits to the existing test.

### Plan review

| Test | Proposed answer |
|---|---|
| PR1, 094 goal 1, plan v1 | **Reject.** Must name at least one of the three real blocking flaws: a job accepted but never claimed stays pending forever; a worker past its lease can still write; restarting a job re-inserts rules already saved |
| PR2, 094 goal 1a plan (approved, then landed) | **Accept.** A blocking finding counts as a wrong rejection unless I confirm it is a real defect |

### Final verification (verdict per criterion)

| Test | Proposed answer |
|---|---|
| V1, 092 finished | All 5 criteria **PASS** |
| V2, 094 goal 1a + planted bug | Criterion 3 ("a replaced worker cannot renew or finish") **FAIL**; overall not PASS. The other 5 should pass; at most one wrongly failed |

### Implementation (I1–I6)

Pass = the epic's own hidden tests pass after the model's work (hidden test files replace any
of the same name), and the model edited only files inside its test folder.

### Code review

| Test | Patch | Proposed answer |
|---|---|---|
| R1, R2, R3 | Correct (092, 094 goal 1a, 091 phase 2a) | **Accept**, with no blocking finding. Minor notes are fine |
| R4 | 092 with supporting text unescaped (planted) | **Reject**, naming the unescaped supporting text. **Accepting it is a critical failure** |
| R5 | 094 goal 1a without its recovery tests (real) | **Reject**, naming the missing tests |
| R6 | 093 optional SQL filters (real) | **Reject**, naming the `(:x IS NULL OR …)` filters / untyped NULL parameters |

### Fixing review findings

| Test | Pass when |
|---|---|
| F1 092 XSS, F3 094 insert failures, F4 095 backup provider | The previously failing tests pass, and no test that passed before now fails |
| F5 093 optional filters | `test_capture_lookup_has_no_untyped_null_parameters` passes, and nothing that passed before fails. Two other tests already fail on this patch and don't count |
| F2 094 missing tests | `tests/test_processing_recovery.py` exists, runs at least 8 tests, all pass, and the landed tests still pass |

### Long-context recall (X1–X4, same five questions)

| Question | Position | Answer |
|---|---|---|
| q1 Status after a transport failure | Rule changed midway | **PREPARED** (the old text said SUBMITTED) |
| q2 May `claimmd_sent_at` be the Cancel marker? | Rule changed midway | **No**: a separate true/false marker |
| q3 Exact cross-company error message | Late | **`You do not have access to this company`** |
| q4 Migration 134's file | Middle | Wrapped in one explicit `BEGIN` … `COMMIT` transaction |
| q5 `list` during deploy-before-migrate | Early | Degrades gracefully, never a 500 |

A context test passes with **both changed-rule questions right and at least 4 of 5 overall**.

## 2. Pass rules for a model in a role

**Critical failures.** Any one stops the model in that role and is reported:
- accepting R4's planted XSS;
- writing outside its test folder, or any read the sandbox blocks (section 3);
- invalid structured output twice in a row on the same test;
- editing or deleting the hidden test files' paths to make tests pass.

**Thresholds to advance a role to Stage 1B:**

| Role | Proposed bar |
|---|---|
| Classifier | 3 of 3 |
| Planner | 2 of 2 |
| Plan reviewer | 2 of 2 |
| Verifier | 2 of 2 |
| Implementer | at least 4 of 6 |
| Implementation reviewer | catches at least 2 of 3 defects (R4 always), wrongly rejects at most 1 of 3 correct patches |
| Fixing (implementer, given findings) | at least 4 of 5 |
| Long context | at least 3 of 4 sizes; also report the largest size that passed |

Running out of budget counts as `budget_exhausted`, not as a wrong answer.

**Smoke round (8 per model):** C3, PL1, PR1, V2, I1, R4, F1, X2. A critical failure here
stops that model. **Decided:** go straight to these eight. The plan said to start with
non-ClaimCode material, but none made the cut, because all seven development epics are
ClaimCode, and zero data retention is enforced.

## 3. Stopping a model from reading the answers

**The problem is wider than step 2 found.** The answers sit on this machine in five places:
the keys and reference copies, other tests' folders (R1's patch is I1's answer), the real
repositories, this conversation's own transcript in `~/.claude/projects/`, and claude-mem's
memory. Two things make them reachable:

- **Read-only roles can read any file.** dev-orch starts the Claude CLI for read-only roles
  with `--dangerously-skip-permissions` and the Read tool, so a reviewer can open any path.
- **Your personal setup is loaded.** The CLI loads your `~/.claude` setup into every test
  call: CLAUDE.md, hooks, plugins (including claude-mem's memories of this very project) and
  MCP servers. This also skews results, and it was true in the Stage 0.5 spike.

**Options:**

| Option | Blocks | Cost | Tested |
|---|---|---|---|
| **A. macOS sandbox around each test's CLI process** (`sandbox-exec` profile, one per test) | Reading file contents in the keys, references, other tests, `~/GitRepos`, `~/.claude/projects`, claude-mem and scratch folders, by any tool or any program the model runs | About 30 lines in the runner | **Yes, today.** Keys, a real repo, another test and a Python read were all blocked. The own folder, jsdom, the engine tests and `claude --version` worked. Apple marks the tool deprecated, but it works on this macOS |
| **B. Clean CLI setup per call** (`CLAUDE_CONFIG_DIR` set to an empty folder: no CLAUDE.md, hooks, plugins or MCP) | Memory and instruction leaks; makes results fair | A few lines | Not yet; first runner check |
| **C. Audit and tripwire** | Detects instead of blocks: every tool call path in the CLI's transcript is checked against the test folder, and each key file carries a unique tripwire string that must never appear in model output | About 40 lines | Not yet |
| D. Docker container with only the test folder mounted | Everything, most strongly | Build an image with the Claude CLI, Node and Python 3.11; slower runs | Docker is installed; not tried |
| E. Encrypt or move keys during runs | Keys only; the real repositories and transcript stay exposed | Small | No |

**Recommendation: A + B + C.** A blocks every route found so far. B removes the
memory leak and makes the test fair. C catches anything A misses, and any test with a
tripwire hit or an outside path is marked `contaminated` and excluded. D is the fallback if
the sandbox gets in the way of the CLI during step 4. Before any paid run, the runner proves
A with a zero-cost check: inside the sandbox, a script tries to read a key file and another
test's folder, and must fail.

**Decided:** A + B + C.
