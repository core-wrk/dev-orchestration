Implement Epic 094 goal 1a (safe job claiming and honest result counts, data layer only); FRD at docs/03-epics-and-features/backlog/epic-094-recoverable-rule-processing/requirements/frd-recoverable-rule-processing.md

## Goal

The database can say, safely, which worker owns a job and how many attempts it has used. Saving
rules reports saved, duplicate and failed candidates separately, and a batch's status always
matches its children. No new job status is added, so the dashboard and a not-yet-migrated
database keep working.

## Not covered by this goal

- A child whose final write fails stays `processing`, and its batch stays `processing` with it
  (a batch never looks finished while a child is running). Ending such stuck children is the
  sweep's job in part B (`epic-094-goal-1b-plan.md`), which then recomputes the batch.

- Invalid (rejected) candidates are already saved separately as rejected outputs; they are not
  added to job counts here.
- The two-caller claim test against a real PostgreSQL database is a manual step after the run:
  apply migration 008 to a disposable database (never production) and run the test there.
  This goal's automated checks use unit tests only and do not claim real-database concurrency.

## Clarification

Result keys. `insert_rules_batch` keeps `inserted_count`, `possible_duplicate_count`, `error_count` and `possible_duplicates`, and replaces `errors` with `failed_candidates`: a list of `{"rule_summary": ..., "error": ...}`. The final `update_processing_job(job_id, status, result)` call's `result` includes `inserted_count`, `failed_candidates` and `error` (the cause when every insert failed, else None). `process_document_pipeline` returns `success` (False only when every insert failed), `error`, `rules_inserted`, `failed_count` and `failed_candidates`.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `tests/test_processing_recovery.py`

Public names and signatures the change must provide (new or changed):

`database/cloudsql_client.py`:
- `def CloudSQLClient.claim_job(self, job_id: str, lease_seconds: int)`
- `def CloudSQLClient.renew_lease(self, job_id: str, attempt: Optional[int], lease_seconds: int)`
- `def CloudSQLClient.finish_job(self, job_id: str, status: str, failure_reason: Optional[str], attempt: Optional[int]=None)`
