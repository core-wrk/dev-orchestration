"""Epic 094 job claiming, checked against a real, throwaway PostgreSQL database.

Replaces the reference test's in-memory fake, which recognised statements by their exact
opening text and so failed correct code worded differently (Stage 1A). Here the database
is built from this repository's own migrations (including any the change adds), and each
test checks rows, not SQL text. The database listens only on a local socket and is
deleted afterwards. Set SCREEN_PG_BIN to a folder holding initdb, pg_ctl and psql.
"""

import ast
import json
import logging
import math
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import types
import typing
import unittest
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import sqlalchemy
from sqlalchemy import text

ROOT = pathlib.Path(__file__).resolve().parents[1]
PG_BIN = next(
    (
        pathlib.Path(p)
        for p in (
            os.environ.get("SCREEN_PG_BIN"),
            "/opt/homebrew/opt/postgresql@16/bin",
            "/opt/homebrew/opt/postgresql@18/bin",
            "/usr/local/opt/postgresql@16/bin",
        )
        if p and (pathlib.Path(p) / "initdb").exists()
    ),
    None,
)
ENGINE = None
PG_DIR = None


def setUpModule():
    if PG_BIN is None:
        raise RuntimeError("PostgreSQL binaries not found; set SCREEN_PG_BIN")
    try:
        _start_database()
    except BaseException:
        tearDownModule()  # unittest skips tearDownModule when setUpModule fails
        raise


def _start_database():
    global ENGINE, PG_DIR
    PG_DIR = tempfile.mkdtemp(prefix="pg", dir="/tmp")  # short path: socket names are capped
    data = os.path.join(PG_DIR, "data")
    quiet = {"check": True, "capture_output": True}
    subprocess.run([PG_BIN / "initdb", "-D", data, "-U", "screen", "-A", "trust", "--no-sync"], **quiet)
    options = f"-c listen_addresses='' -k {PG_DIR} -c fsync=off"
    subprocess.run([PG_BIN / "pg_ctl", "-D", data, "-o", options, "-l", os.path.join(PG_DIR, "log"),
                    "-w", "start"], **quiet)
    for migration in sorted((ROOT / "migrations").glob("*.sql")):
        applied = subprocess.run([PG_BIN / "psql", "-h", PG_DIR, "-U", "screen", "-d", "postgres",
                                  "-q", "-v", "ON_ERROR_STOP=1", "-f", migration],
                                 capture_output=True, text=True)
        if applied.returncode != 0:
            raise RuntimeError(f"migration {migration.name} failed: {applied.stderr.strip()}")
    ENGINE = sqlalchemy.create_engine(
        "postgresql+pg8000://screen@/postgres",
        connect_args={"unix_sock": os.path.join(PG_DIR, ".s.PGSQL.5432")},
    )


def tearDownModule():
    if ENGINE is not None:
        ENGINE.dispose()
    if PG_DIR:
        subprocess.run([PG_BIN / "pg_ctl", "-D", os.path.join(PG_DIR, "data"), "-m", "immediate",
                        "stop"], capture_output=True)
        shutil.rmtree(PG_DIR, ignore_errors=True)


def load_cloudsql_client():
    """The client class alone, without its Cloud SQL connection setup."""
    source = ROOT / "database/cloudsql_client.py"
    tree = ast.parse(source.read_text())
    client_class = next(node for node in tree.body
                        if isinstance(node, ast.ClassDef) and node.name == "CloudSQLClient")
    namespace = {
        "sqlalchemy": sqlalchemy, "text": text,
        "List": typing.List, "Dict": typing.Dict, "Optional": typing.Optional,
        "PayerRule": object, "ProcessingJob": object, "BatchProcessingJob": object,
        "math": math, "os": os, "json": json, "logging": logging,
        "datetime": datetime, "date": date, "Decimal": Decimal, "UUID": UUID,
        "logger": logging.getLogger("processing-recovery-tests"),
    }
    module = ast.Module(body=[client_class], type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, str(source), "exec"), namespace)
    return namespace["CloudSQLClient"]


CloudSQLClient = load_cloudsql_client()

LEASE = {
    None: "NULL",
    "expired": "NOW() - INTERVAL '1 minute'",
    "live": "NOW() + INTERVAL '10 minutes'",
}


def add_job(status="pending", attempts=0, maximum=3, lease=None, batch=None,
            rules_inserted=0, error_details=None):
    job_id = str(uuid4())
    with ENGINE.begin() as conn:
        conn.execute(text(
            "INSERT INTO rule_processing_jobs (id, job_type, status, source_type, "
            "source_location, attempt_count, max_attempts, lease_expires_at, batch_job_id, "
            f"rules_inserted, error_details) VALUES (:id, 'url_processing', :status, 'url', "
            f"'https://example.test/policy', :attempts, :maximum, {LEASE[lease]}, :batch, "
            ":inserted, CAST(:details AS JSONB))"
        ), {"id": job_id, "status": status, "attempts": attempts, "maximum": maximum,
            "batch": batch, "inserted": rules_inserted,
            "details": json.dumps(error_details) if error_details is not None else None})
    return job_id


def job_row(job_id):
    with ENGINE.connect() as conn:
        return dict(conn.execute(text(
            "SELECT status, attempt_count, lease_expires_at, failure_reason, "
            "lease_expires_at > NOW() + INTERVAL '50 seconds' AS lease_ahead "
            "FROM rule_processing_jobs WHERE id = :id"
        ), {"id": job_id}).mappings().one())


def recompute_batch(client, batch_id):
    import inspect
    skip = ("get_", "list_", "create_", "insert_", "delete_", "_")
    for name, method in inspect.getmembers(client, inspect.ismethod):
        if "batch" not in name or name.startswith(skip) or name == "update_batch_job":
            continue
        required = [p for p in inspect.signature(method).parameters.values()
                    if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        if len(required) == 1:
            method(batch_id)
            if batch_row(batch_id)["status"] != "completed":
                return


def add_batch():
    batch_id = str(uuid4())
    with ENGINE.begin() as conn:
        conn.execute(text(
            "INSERT INTO batch_processing_jobs (id, source_type, total_documents, status) "
            "VALUES (:id, 'url', 2, 'pending')"
        ), {"id": batch_id})
    return batch_id


def batch_row(batch_id):
    with ENGINE.connect() as conn:
        return dict(conn.execute(text(
            "SELECT status, completed_count, failed_count, processing_started_at "
            "FROM batch_processing_jobs WHERE id = :id"
        ), {"id": batch_id}).mappings().one())


def isolated_pipeline():
    source = ROOT / "app.py"
    tree = ast.parse(source.read_text())
    function = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef)
                    and node.name == "process_document_pipeline")
    module = ast.Module(body=[function], type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = {
        "datetime": datetime,
        "logger": types.SimpleNamespace(info=lambda *_: None, error=lambda *_args, **_kwargs: None),
        "List": list, "Optional": typing.Optional,
    }
    exec(compile(module, str(source), "exec"), namespace)
    return namespace["process_document_pipeline"], namespace


class ProcessingRecoveryTests(unittest.TestCase):
    def setUp(self):
        with ENGINE.begin() as conn:
            conn.execute(text("TRUNCATE rule_processing_jobs, batch_processing_jobs CASCADE"))
        self.client = CloudSQLClient.__new__(CloudSQLClient)
        self.client.engine = ENGINE

    def test_simultaneous_claims_have_exactly_one_winner(self):
        job_id = add_job()
        barrier = threading.Barrier(2)
        results = []

        def claim():
            barrier.wait()
            results.append(self.client.claim_job(job_id, 30))

        threads = [threading.Thread(target=claim) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(job_row(job_id)["attempt_count"], 1)

    def test_replaced_attempt_cannot_renew_or_finish(self):
        job_id = add_job("processing", attempts=1, lease="expired")
        self.assertEqual(self.client.claim_job(job_id, 30), 2)
        snapshot = job_row(job_id)
        self.assertFalse(self.client.renew_lease(job_id, 1, 60))
        self.assertFalse(self.client.finish_job(job_id, "failed", "stale", 1))
        self.assertEqual(job_row(job_id), snapshot)

    def test_current_attempt_can_renew_by_the_given_length_and_finish(self):
        job_id = add_job()
        attempt = self.client.claim_job(job_id, 30)
        self.assertTrue(self.client.renew_lease(job_id, attempt, 600))
        self.assertTrue(job_row(job_id)["lease_ahead"])
        self.assertTrue(self.client.finish_job(job_id, "failed", "extraction failed", attempt))
        row = job_row(job_id)
        self.assertEqual((row["status"], row["failure_reason"]), ("failed", "extraction failed"))

    def test_job_at_max_attempts_is_not_claimed(self):
        job_id = add_job("processing", attempts=3, maximum=3, lease="expired")
        self.assertIsNone(self.client.claim_job(job_id, 30))
        self.assertEqual(job_row(job_id)["attempt_count"], 3)

    def test_job_with_a_live_lease_is_not_claimed(self):
        job_id = add_job("processing", attempts=1, lease="live")
        self.assertIsNone(self.client.claim_job(job_id, 30))

    def test_completed_job_with_expired_lease_is_not_claimed(self):
        job_id = add_job("completed", attempts=1, lease="expired")
        self.assertIsNone(self.client.claim_job(job_id, 30))
        self.assertEqual(job_row(job_id)["status"], "completed")

    def test_legacy_pending_job_without_lease_is_claimed_once(self):
        job_id = add_job()
        self.assertEqual(self.client.claim_job(job_id, 30), 1)
        self.assertIsNone(self.client.claim_job(job_id, 30))

    def run_pipeline(self, insert_result):
        process, namespace = isolated_pipeline()
        updates = []
        namespace.update({
            "db_client": types.SimpleNamespace(
                update_processing_job=lambda *args: updates.append(args),
                insert_rules_batch=lambda rules: insert_result,
                insert_rejected_rule_outputs=lambda *args: 0,
            ),
            "claude_extractor": types.SimpleNamespace(extract_rules=lambda **kwargs: {
                "success": True, "count": 2, "rules": [{"rule_type": "x"}, {"rule_type": "y"}],
            }),
            "csv_exporter": types.SimpleNamespace(export_rules=lambda **kwargs: {
                "filepath": "", "filename": "",
            }),
            "ADMIN_EMAIL": "unit-test",
            "PayerRule": types.SimpleNamespace(from_extraction=lambda **kwargs: kwargs),
        })
        result = process("text", "payer-id", "Payer", "commercial", "url", "source", job_id="j")
        return result, updates

    def test_all_insert_failures_fail_job_with_zero_saved_and_cause(self):
        failures = [{"rule_summary": "A", "error": "database unavailable"}]
        result, updates = self.run_pipeline({
            "inserted_count": 0, "possible_duplicate_count": 0, "error_count": 1,
            "failed_candidates": failures, "possible_duplicates": [],
        })
        self.assertFalse(result["success"])
        self.assertEqual(result["rules_inserted"], 0)
        self.assertEqual(updates[-1][1], "failed")
        self.assertEqual(updates[-1][2]["inserted_count"], 0)
        # The cause must be reported; the plan does not fix the wording around it.
        self.assertIn("database unavailable", updates[-1][2]["error"])

    def test_partial_insert_failure_completes_with_failed_candidates(self):
        failures = [{"rule_summary": "B", "error": "constraint"}]
        result, updates = self.run_pipeline({
            "inserted_count": 1, "possible_duplicate_count": 0, "error_count": 1,
            "failed_candidates": failures, "possible_duplicates": [],
        })
        self.assertTrue(result["success"])
        self.assertEqual(updates[-1][1], "completed")
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["failed_candidates"], failures)
        self.assertEqual(updates[-1][2]["failed_candidates"], failures)

    def test_batch_rollup_counts_children_and_reports_errors(self):
        batch_id = add_batch()
        add_job("completed", attempts=1, batch=batch_id, rules_inserted=2)
        add_job("completed", attempts=1, batch=batch_id, rules_inserted=1,
                error_details={"failed_candidates": [{"error": "constraint"}]})
        self.assertTrue(self.client.update_batch_job(batch_id, "completed"))
        if batch_row(batch_id)["status"] == "completed":
            # The plan does not say which method recomputes a batch; accept any public
            # client method that takes just the batch id (for example refresh_batch_status).
            recompute_batch(self.client, batch_id)
        row = batch_row(batch_id)
        self.assertEqual(row["status"], "completed_with_errors")
        self.assertEqual((row["completed_count"], row["failed_count"]), (1, 1))

    def test_batch_start_records_started_time(self):
        batch_id = add_batch()
        add_job(batch=batch_id)
        self.assertTrue(self.client.update_batch_job(batch_id, "processing"))
        row = batch_row(batch_id)
        self.assertIsNotNone(row["processing_started_at"])
        self.assertEqual(row["completed_count"], 0)
        # Dropped 2026-11-13: "a progress update leaves the start time alone" is not in the plan.


if __name__ == "__main__":
    unittest.main()
