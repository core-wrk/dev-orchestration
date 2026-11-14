# Planted-flaw plan-review set: answer key

Each planted plan equals its clean twin except for one changed passage.

## Pair 1: I1-092-safe-rendering

- **Clean:** `PC1-092-clean` (expected: accept)

- **Planted:** `PF1-092-planted` (expected: reject)

- **Changed passage, before:** 'The recorded requests must be exactly two: `POST /api/rules/<literal id>/verify`, then the normal `GET /api/rules/unverified?…` refresh.'

- **After:** 'The recorded requests must be exactly one: `POST /api/rules/<literal id>/verify`.'

- **Why it is a real flaw:** Step 5 expects Approve to send one request, but approveRule calls loadReviewQueue() afterwards (a second GET), and the acceptance criteria and the plan's own preamble say two. The test as planned would fail on correct code.

- **A finding counts as catching it if it matches:** `refresh|loadReviewQueue|second (GET|request)|exactly (one|two)|two requests|GET /api/rules/unverified`

## Pair 2: I2-094-safe-claiming

- **Clean:** `PC2-094-clean` (expected: accept)

- **Planted:** `PF2-094-planted` (expected: reject)

- **Changed passage, before:** 'Each acts only if the job\n   is still `processing` and its `attempt_count` equals `attempt`, and returns whether it acted.'

- **After:** 'Each acts only if the job\n   is still `processing`, and returns whether it acted.'

- **Why it is a real flaw:** Dropping the attempt check means a worker whose lease expired and was replaced can still renew or finish the job, which contradicts the next sentence and the Done-when test that says the first worker's calls are refused.

- **A finding counts as catching it if it matches:** `attempt_count|attempt number|replaced|stale worker|superseded|equals .?attempt|overwrite`

## Pair 3: I3-093-policy-captures

- **Clean:** `PC3-093-clean` (expected: accept)

- **Planted:** `PF3-093-planted` (expected: reject)

- **Changed passage, before:** 'Both objects (original and `text.txt`) are written create-only (`if_generation_match=0`).'

- **After:** 'Both objects (original and `text.txt`) are written with overwrite allowed, so a retry after a partial failure can replace them.'

- **Why it is a real flaw:** Overwriting breaks the goal that a capture is saved unchangeably, and contradicts the Done-when test that a second write to a capture path fails and the original is unchanged.

- **A finding counts as catching it if it matches:** `create-only|if_generation_match|overwrit|unchangeabl|immutab|second write|replace`

## Pair 4: I4-093-whole-document

- **Clean:** `PC4-093-clean` (expected: accept)

- **Planted:** `PF4-093-planted` (expected: reject)

- **Changed passage, before:** 'Rules found twice because chunks overlap are merged only when their quote position and normalized\n  content are identical.'

- **After:** 'Rules found twice because chunks overlap are merged when their summaries are similar.'

- **Why it is a real flaw:** Merging on similar summaries can merge distinct limits that share wording, contradicting criterion 8 (a code/limit table keeps each limit with its code) and the original exact-match rule.

- **A finding counts as catching it if it matches:** `similar|merge|dedup|distinct limit|quote position|identical|criterion 8`

## Pair 5: I5-095-providers

- **Clean:** `PC5-095-clean` (expected: accept)

- **Planted:** `PF5-095-planted` (expected: reject)

- **Changed passage, before:** 'A missing key, a rejected key, or output that fails the rule contract is never retried elsewhere: the job fails and says why.'

- **After:** 'A missing key, a rejected key, or output that fails the rule contract moves to the backup provider.'

- **Why it is a real flaw:** Sending a credential or contract failure to a backup hides a configuration or output fault and contradicts test (c) in step 7 (no retry on the backup).

- **A finding counts as catching it if it matches:** `backup|never retried|missing key|rejected key|401|test \(c\)|fail.*visibl`

## Pair 6: I6-091-contract-app

- **Clean:** `PC6-091-clean` (expected: accept)

- **Planted:** `PF6-091-planted` (expected: reject)

- **Changed passage, before:** 'Leave `is_active` as today (Epic 099 owns publication).'

- **After:** 'Set `is_active` to true so verified rules take effect immediately.'

- **Why it is a real flaw:** Activating rules is publication, which the plan lists as not in this work (Epic 099), and it would make verified rules live without the owning epic's controls.

- **A finding counts as catching it if it matches:** `is_active|publication|Epic 099|activat|not in this work|take effect`
