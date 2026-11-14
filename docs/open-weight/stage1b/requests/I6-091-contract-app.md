Implement Epic 091 Phase 2a in claimcode-app: make ingest-verified-payer-rule read the engine's contract rows (the stored database row, published unchanged), via one shared mapping function that decides what the unchanged validate-payer-rules may execute, and show stored scope, dates and approval in the payer rules browser. Copy the engine's inputs/engine-contracts/ schema and fixtures unchanged into this repository for tests. Do not modify the engine repository, process-payer-document, or validate-payer-rules.

## What the engine actually sends

When a reviewer verifies a rule, the engine publishes **the stored database row unchanged**
(`app.py` verify endpoint → `services/pubsub_publisher.py` `build_message`). The event is
`{event_type: "rule_verified", timestamp, source_project, rule: <row>}`. A contract row has
`contract_version: 1` and these fields:
- **Executable meaning is inside `conditions` and `actions`.**
  - Unit limit: `conditions = {executable_kind: "unit_limit", service_codes, limit, timeframe}`.
  - Required modifier: `conditions = {executable_kind: "required_modifier", service_codes}` and
    `actions = {required_modifier: [...]}`.
  - Code pair: `conditions = {executable_kind: "prohibited_code_pair", service_codes}` and
    `actions = {prohibited_code_pair: [...]}`.
  - Advisory: `conditions` has no `executable_kind` and holds free-form evidence.
  - `conditions.plan_restrictions` is present when the source states them.
- **Evidence:** `supporting_text` (quote) and `supporting_location` (page/section; may be empty for
  advisory rules).
- **Confidence:** `confidence_score` plus `confidence_provenance` (`{type: self_rated |
  independent_model | calibrated, ...}`).
- **Approval:** `approval_method` (`automated`, `human`, `manual`), `human_verified`,
  `verified_by`, `verified_at`. A verified event normally has `approval_method: human`.
- **Scope and dates:** `specialty` (canonical names or `unknown`), `applicability_status`,
  `jurisdiction`, `source_publication_date`, `effective_date`, `expiration_date`.
- **Other fields:** `rule_revision`, `source_identity`, `raw_output`, `severity`,
  `remediation_guidance`, `violation_message`, plus the older columns.

**Do not run a contract checker on this row.** It is already normalized. Re-checking the stored
shape would turn a valid daily limit into advisory and silently drop the check.

## Not in this work

`process-payer-document` and the app's extraction prompt, specialty loading, document dates and
chunk deduplication (Phase 2b). Changing what `validate-payer-rules` checks (Epic 098).
Publication (Epic 099). Revisions and stale events (Epic 097). Applying migrations, backfills,
deploying, pushing or merging.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `functions/src/__tests__/ingest-verified-payer-rule.test.ts`
- `functions/src/__tests__/validate-payer-rules.test.ts`
- `src/components/payer-rules/__tests__/PayerRulesBrowser.test.tsx`
- `src/hooks/__tests__/usePayerRules.contract.test.tsx`

Public names and signatures the change must provide (new or changed):

`functions/src/lib/payer-rule-contract.ts`:
- `export interface ContractRuleRow`
- `export interface ContractRuleMapping`
- `export function mapContractRule(rule: ContractRuleRow): ContractRuleMapping`
