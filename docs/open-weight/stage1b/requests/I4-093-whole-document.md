Implement Epic 093 engine goal 2 per the FRD in docs/03-epics-and-features/backlog/epic-093-policy-source-capture/requirements/ (criteria 6 and 8-11, engine half). Engine repository only; do not touch claimcode-app or terraform/. All paths in the plan are inside the scope fence. Goal 1 is merged: policy_capture/, migration 005 and capture IDs on rules and jobs already exist; build on them. Keep new logic standard-library-only in policy_capture/; never call real Google Cloud, Cloud SQL or model APIs from tests (stub the Anthropic client). Write migrations/006_rule_capture_evidence.sql as additive SQL and never apply it. SQL must not use ':param IS NULL' optional filters (pg8000 cannot type them); add clauses in Python instead. Tests that claim database persistence must call the real cloudsql_client method against a recording fake engine. In verification/results.md give every criterion row its own exact command and result. Changes you make in your own worktree during this run are yours to continue and fix.

## Goal

Extraction reads the whole saved text instead of the first 100,000 characters. Every rule records which
capture it came from, how much of the document was read, and exactly where its quote sits in the saved
text. Text inside a document cannot change the engine's instructions or a rule's approval.

## Decisions

- Chunks split at page breaks, then at blank lines or headings, under a configured size, with a
  configured overlap. Each chunk records its character range.
- A chunk whose model call or parse fails does not fail silently. Rules from good chunks are kept, every
  rule's coverage says incomplete with the unread ranges, and the job records the failed ranges. If every
  chunk fails, the job fails.
- The engine finds each quote in the saved text itself, ignoring whitespace differences only. Not found
  is `span_status=not_found`, never a guessed position.
- Rules found twice because chunks overlap are merged only when their quote position and normalized
  content are identical.
- The contract stays at version 1. New fields are required only for rules with a `capture_id`.

## Not in this goal

The app half, provider adapters (Epic 095), applying migrations, deploying.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `tests/test_policy_sources.py`

Public names and signatures the change must provide (new or changed):

`app.py`:
- `def process_document_pipeline(text: str, payer_id: str, payer_name: str, payer_type: Optional[str], source_type: str, source_location: str, source_title: Optional[str]=None, specialty: Optional[List[str]]=None, jurisdiction: Optional[str]=None, source_document_date: Optional[str]=None, effective_date: Optional[str]=None, expiration_date: Optional[str]=None, job_id: Optional[str]=None, source_id: Optional[str]=None, capture_id: Optional[str]=None, original_sha256: Optional[str]=None, extracted_text_sha256: Optional[str]=None, captured_at: Optional[str]=None, source_coverage: Optional[dict]=None)`

`database/models.py`:
- `def PayerRule.from_extraction(cls, extracted_rule: Dict, payer_name: str, payer_type: str, payer_id: Optional[str]=None, source_type: Optional[str]=None, source_url: Optional[str]=None, source_title: Optional[str]=None, created_by: Optional[str]=None, jurisdiction: Optional[str]=None, source_document_date: Optional[date]=None, effective_date: Optional[date]=None, expiration_date: Optional[date]=None, source_id: Optional[str]=None, capture_id: Optional[str]=None, source_coverage: Optional[Dict]=None, evidence_span: Optional[Dict]=None)`
- `PayerRule attributes: payer_name, payer_type, rule_type, rule_summary, conditions, actions, payer_id, id, jurisdiction, specialty, cpt_codes, icd_codes, modifier_codes, user_friendly_description, violation_message, remediation_guidance, supporting_text, human_verified, confidence_score, extraction_method, verified_by, verified_at, source_document_type, source_document_url, source_document_title, source_document_date, effective_date, expiration_date, severity, denial_risk, tags, notes, created_by, last_modified_by, raw_output, contract_version, rule_revision, source_identity, supporting_location, approval_method, confidence_provenance, applicability_status, possible_duplicate_of, source_publication_date, source_id, capture_id, source_coverage, evidence_span`

`policy_capture/__init__.py`:
- `def split_text_chunks(text, coverage=None, max_chars=20000, overlap=500)`
- `def find_quote_span(text, quote, within=None)`
- `def page_for_position(coverage, position)`

`processors/claude_extractor.py`:
- `def ClaudeExtractor.extract_rules(self, text: str, payer_name: str, payer_type: str=None, specialty: List[str]=None, jurisdiction: str=None, source_document_date: str=None, effective_date: str=None, expiration_date: str=None, source_location: str=None, source_type: str=None, source_title: str=None, payer_id: str=None, source_id: str=None, capture_id: str=None, original_sha256: str=None, extracted_text_sha256: str=None, captured_at: str=None, source_coverage: Dict=None)`
