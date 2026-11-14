Implement Epic 093 engine goal 1 per the FRD in docs/03-epics-and-features/backlog/epic-093-policy-source-capture/requirements/ (criteria 1-5, 7 and 12). Engine repository only; do not touch claimcode-app or terraform/. All paths in the plan are inside the scope fence in .ai/project.yaml and AGENTS.md. Put new logic in a standard-library-only package policy_capture/ with injected storage and lookup; import google.cloud.storage only at runtime. Write migrations/005_policy_captures.sql as additive SQL and never apply it. Never call real Google Cloud, Cloud SQL or model APIs from tests. Do not do goal 2 work (chunking, the 100,000-character limit, quote spans, contract schema fields, CSV or event fields). Changes you make in your own worktree during this run are yours to continue and fix.

## Goal

Every processed PDF or web page is saved once, unchangeably, in the captures bucket: original file plus exact extracted text. Stored rules and jobs record their capture. Partly readable, partly delivered, or unfetchable documents are reported plainly, never as complete.

## Decisions

- New logic goes in a standard-library-only package, `policy_capture/`. The storage client and capture lookup are passed in, so tests use in-memory fakes.
- A **source** is one logical policy. For web, it is the payer plus the cleaned-up submitted URL. For a PDF, an existing capture with identical bytes for the same payer is reused; otherwise it is a new source unless the operator names a `source_id`. A **capture** is one exact set of bytes, and identical bytes reuse it.
- Both objects (original and `text.txt`) are written create-only (`if_generation_match=0`).
- The saved text is exactly the text handed to extraction.
- A web page counts as complete only when the server returned the whole document. Anything else is incomplete, with the reason recorded.

## Not in this goal

Everything in goal 2; applying the migration or Terraform; deploying; the app.

## Clarification

`capture_document(storage_bucket, original, text, coverage, lookup, persist, source_id=None)`: `storage_bucket` is a google-cloud-storage bucket (`bucket.blob(name).upload_from_string(data, if_generation_match=0)` and `bucket.blob(name).download_as_bytes()`). The two objects are `captures/<capture_id>/original` and `captures/<capture_id>/text.txt`. `lookup(original_sha256, source_id)` is called with two positional arguments and returns the stored capture (a dict) for identical bytes, or None. `persist(capture)` is called with the new capture dict and returns a dict with at least `source_id`. `capture_document` returns a dict with `capture_id`, `source_id`, `original_sha256`, `extracted_text_sha256`, `text` and `coverage`; when identical bytes reuse a capture, `text` and `coverage` are the saved ones, not this run's. `read_text_range(storage_bucket, capture_id, char_start, char_end)` reads `captures/<capture_id>/text.txt`.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `tests/test_policy_sources.py`

Public names and signatures the change must provide (new or changed):

`app.py`:
- `def save_policy_document(payer_id, source_type, original, text, coverage, source_url=None, final_url=None, source_id=None, source_dates=None)`
- `def save_failed_capture(*args, **kwargs)`
- `def process_document_pipeline(text: str, payer_id: str, payer_name: str, payer_type: Optional[str], source_type: str, source_location: str, source_title: Optional[str]=None, specialty: Optional[List[str]]=None, jurisdiction: Optional[str]=None, source_document_date: Optional[str]=None, effective_date: Optional[str]=None, expiration_date: Optional[str]=None, job_id: Optional[str]=None, source_id: Optional[str]=None, capture_id: Optional[str]=None)`
- `async def process_pdf(background_tasks: BackgroundTasks, file: UploadFile=File(...), payer_id: str=Form(...), payer_name: str=Form(...), payer_type: Optional[str]=Form(None), document_title: Optional[str]=Form(None), document_date: Optional[str]=Form(None), jurisdiction: Optional[str]=Form(None), effective_date: Optional[str]=Form(None), expiration_date: Optional[str]=Form(None), specialty: Optional[str]=Form(None), source_id: Optional[str]=Form(None))`

`database/cloudsql_client.py`:
- `def CloudSQLClient.insert_rejected_rule_outputs(self, rejected: List[Dict], source_identity: Dict, job_id: Optional[str], source_id: Optional[str]=None, capture_id: Optional[str]=None)`
- `def CloudSQLClient.find_policy_capture(self, payer_id: str, original_sha256: str, source_id: Optional[str]=None, normalized_url: Optional[str]=None, source_type: Optional[str]=None)`
- `def CloudSQLClient.save_policy_capture(self, payer_id: str, source_type: str, source_url: Optional[str], metadata: Dict, source_id: Optional[str]=None, source_dates: Optional[Dict]=None)`

`database/models.py`:
- `def PayerRule.from_extraction(cls, extracted_rule: Dict, payer_name: str, payer_type: str, payer_id: Optional[str]=None, source_type: Optional[str]=None, source_url: Optional[str]=None, source_title: Optional[str]=None, created_by: Optional[str]=None, jurisdiction: Optional[str]=None, source_document_date: Optional[date]=None, effective_date: Optional[date]=None, expiration_date: Optional[date]=None, source_id: Optional[str]=None, capture_id: Optional[str]=None)`
- `PayerRule attributes: payer_name, payer_type, rule_type, rule_summary, conditions, actions, payer_id, id, jurisdiction, specialty, cpt_codes, icd_codes, modifier_codes, user_friendly_description, violation_message, remediation_guidance, supporting_text, human_verified, confidence_score, extraction_method, verified_by, verified_at, source_document_type, source_document_url, source_document_title, source_document_date, effective_date, expiration_date, severity, denial_risk, tags, notes, created_by, last_modified_by, raw_output, contract_version, rule_revision, source_identity, supporting_location, approval_method, confidence_provenance, applicability_status, possible_duplicate_of, source_publication_date, source_id, capture_id`
- `ProcessingJob attributes: job_type, source_type, source_location, status, payer_id, payer_name, rules_extracted, rules_inserted, extraction_duration_seconds, error_message, error_details, processed_by, processing_started_at, processing_completed_at, source_id, capture_id, batch_job_id, batch_sequence`

`policy_capture/__init__.py`:
- `def sha256(data)`
- `def normalize_url(url)`
- `def pdf_snapshot(page_texts)`
- `def web_coverage(body, text, status_code=None, content_range=None, content_length=None, error=None)`
- `def save_capture(storage_bucket, original, text, metadata, existing_capture=None)`
- `def capture_document(storage_bucket, original, text, coverage, lookup, persist, source_id=None)`
- `def read_text_range(storage_bucket, capture_id, char_start, char_end)`
