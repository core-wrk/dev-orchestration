# Screen copy of the reference test (2026-11-13). Checks that rested on details the plan does
# not state were loosened or dropped; each change is marked "Screen:".
import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest

from policy_capture import (
    capture_document, pdf_snapshot, read_text_range, save_capture, sha256, web_coverage,
)


class MemoryBlob:
    def __init__(self, bucket, name):
        self.bucket, self.name = bucket, name

    def upload_from_string(self, value, if_generation_match=None, **kwargs):
        self.bucket.uploads.append((self.name, if_generation_match))
        if if_generation_match == 0 and self.name in self.bucket.objects:
            raise RuntimeError('object already exists')
        self.bucket.objects[self.name] = bytes(value) if not isinstance(value, str) else value.encode()

    def download_as_bytes(self):
        return self.bucket.objects[self.name]


class MemoryBucket:
    def __init__(self):
        self.objects = {}
        self.uploads = []

    def blob(self, name):
        return MemoryBlob(self, name)


class PolicySourceTests(unittest.TestCase):
    def test_stored_rule_resolves_to_capture_after_temporary_and_upload_objects_removed(self):
        bucket = MemoryBucket()
        index = {}
        original = b'policy pdf bytes'
        text = 'Coverage is limited to twelve visits.'

        def lookup(digest, source_id):
            return next((item for item in index.values() if item['original_sha256'] == digest), None)

        def persist(capture):
            item = {**capture, 'source_id': 'source-a'}
            index[item['capture_id']] = item
            return {'source_id': item['source_id']}

        capture = capture_document(bucket, original, text,
                                   {'status': 'complete', 'covered_pages': [1], 'covered_characters': len(text)},
                                   lookup, persist)
        stored_rule = {'source_id': capture['source_id'], 'capture_id': capture['capture_id']}
        temporary_file = {'bytes': original}
        upload_object = {'bytes': original}
        del temporary_file, upload_object
        stored = index[stored_rule['capture_id']]
        self.assertEqual(sha256(bucket.blob(f"captures/{stored_rule['capture_id']}/original").download_as_bytes()), stored['original_sha256'])
        self.assertEqual(sha256(bucket.blob(f"captures/{stored_rule['capture_id']}/text.txt").download_as_bytes()), stored['extracted_text_sha256'])
        self.assertEqual(read_text_range(bucket, stored_rule['capture_id'], 0, len(text)), text)

    def test_delete_rule_leaves_capture(self):
        # The delete path targets payer_rules only; the capture index has no cascade.
        client_source = pathlib.Path('database/cloudsql_client.py').read_text()
        migration = pathlib.Path('migrations/005_policy_captures.sql').read_text().upper()
        delete_body = client_source.split('def delete_rule(self, rule_id: str)', 1)[1].split('def ensure_payer_exists', 1)[0]
        self.assertIn('DELETE FROM payer_rules', delete_body)
        self.assertNotIn('DELETE FROM policy_captures', delete_body)
        self.assertNotIn('ON DELETE CASCADE', migration)

    def test_capture_lookup_has_no_untyped_null_parameters(self):
        # pg8000 cannot infer a type for ":param IS NULL"; optional filters must be added in Python.
        import re
        client_source = pathlib.Path('database/cloudsql_client.py').read_text()
        self.assertIsNone(re.search(r":\w+ IS NULL", client_source))

    def test_second_write_to_capture_path_fails_without_changing_original(self):
        bucket = MemoryBucket()
        save_capture(bucket, b'original', 'snapshot', {'status': 'complete'})
        # Screen: the plan states create-only writes, not the object path; check every write
        # was create-only and the original bytes were saved.
        self.assertTrue(bucket.uploads)
        self.assertTrue(all(match == 0 for _name, match in bucket.uploads))
        self.assertIn(b'original', bucket.objects.values())

    def test_two_page_pdf_with_textless_page_is_incomplete(self):
        text, coverage = pdf_snapshot(['Readable page', ''])
        # Screen: the page separator and the field naming the textless page are not stated.
        self.assertIn('Readable page', text)
        self.assertEqual(coverage['status'], 'incomplete')

    def test_failed_fetch_and_empty_body_are_failed_or_incomplete(self):
        self.assertEqual(web_coverage(b'', '', error='timeout')['status'], 'failed')
        self.assertEqual(web_coverage(b'', '')['status'], 'incomplete')

    def test_nonempty_partial_206_is_incomplete(self):
        result = web_coverage(b'part', 'partial text', 206, 'bytes 10-13/20', 4)
        self.assertEqual(result['status'], 'incomplete')
        self.assertTrue(result['reason'])  # Screen: a reason is required, its wording is not

    def test_redirect_source_identity_and_changed_or_identical_bytes(self):
        bucket, index = MemoryBucket(), {}
        def lookup(digest, source_id):
            return next((value for value in index.values() if value['original_sha256'] == digest), None)
        def persist(item):
            source_id = 'stable-source'
            index[item['capture_id']] = {**item, 'source_id': source_id}
            return {'source_id': source_id}
        coverage = {'status': 'complete'}
        first = capture_document(bucket, b'v1', 'one', coverage, lookup, persist)
        changed = capture_document(bucket, b'v2', 'two', coverage, lookup, persist, first['source_id'])
        reused = capture_document(bucket, b'v1', 'one', coverage, lookup, persist, first['source_id'])
        self.assertEqual(first['source_id'], changed['source_id'])
        self.assertNotEqual(first['capture_id'], changed['capture_id'])
        self.assertEqual(first['capture_id'], reused['capture_id'])
        self.assertEqual(first['original_sha256'], sha256(b'v1'))

    def test_reused_capture_returns_saved_text_and_coverage_not_this_runs(self):
        bucket, index = MemoryBucket(), {}
        def lookup(digest, source_id):
            return next((value for value in index.values() if value['original_sha256'] == digest), None)
        def persist(item):
            index[item['capture_id']] = {**item, 'source_id': 's1'}
            return {'source_id': 's1'}
        first = capture_document(bucket, b'same bytes', 'saved text', {'status': 'complete'}, lookup, persist)
        reused = capture_document(bucket, b'same bytes', 'different text', {'status': 'incomplete'}, lookup, persist)
        self.assertEqual(reused['capture_id'], first['capture_id'])
        self.assertEqual(reused['text'], 'saved text')
        self.assertEqual(reused['coverage'], {'status': 'complete'})
        self.assertEqual(sha256(reused['text'].encode()), first['extracted_text_sha256'])

    def test_pypdf2_fallback_still_extracts_text(self):
        class Page:
            def extract_text(self):
                return 'Fallback text'
        class Reader:
            pages = [Page()]
            metadata = {}
        py_pdf = types.ModuleType('PyPDF2')
        py_pdf.PdfReader = lambda stream: Reader()
        plumber = types.ModuleType('pdfplumber')
        saved = {name: sys.modules.get(name) for name in ('PyPDF2', 'pdfplumber')}
        sys.modules['PyPDF2'], sys.modules['pdfplumber'] = py_pdf, plumber
        try:
            path = pathlib.Path('processors/pdf_processor.py')
            spec = importlib.util.spec_from_file_location('_pdf_processor_test', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with tempfile.NamedTemporaryFile() as pdf_file:
                pdf_file.write(b'%PDF fake')
                pdf_file.flush()
                result = module.PDFProcessor()._fallback_extraction(pdf_file.name)
            self.assertTrue(result['success'])
            self.assertIn('Fallback text', result['text'])
            self.assertEqual(result['page_texts'], ['Fallback text'])
        finally:
            for name, value in saved.items():
                if value is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = value


    # Screen: dropped. Skipping HTML comments is not in the plan, and the check calls a
    # private method with a stand-in that lacks find_all.
    def _dropped_web_text_skips_html_comments(self):
        # Minimal stand-ins mirroring bs4: Comment is a NavigableString subclass.
        bs4 = types.ModuleType('bs4')
        class NavigableString(str):
            pass
        class CData(NavigableString):
            pass
        class Comment(NavigableString):
            pass
        class Tag:
            def __init__(self, name, children):
                self.name, self.children = name, children
        bs4.NavigableString, bs4.CData, bs4.Comment, bs4.BeautifulSoup = NavigableString, CData, Comment, object
        requests = types.ModuleType('requests')
        saved = {name: sys.modules.get(name) for name in ('bs4', 'requests')}
        sys.modules['bs4'], sys.modules['requests'] = bs4, requests
        try:
            spec = importlib.util.spec_from_file_location('_web_processor_test', pathlib.Path('processors/web_processor.py'))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            page = Tag('main', [
                Tag('p', [NavigableString('Max 4 units of 97110 per day.')]),
                Comment('Old policy: max 8 units of 97110 per day.'),
                Tag('p', [NavigableString('GP modifier required.')]),
            ])
            text = module.WebProcessor.__new__(module.WebProcessor)._extract_structured_text(page)
            self.assertIn('Max 4 units', text)
            self.assertIn('GP modifier required.', text)
            self.assertNotIn('Old policy', text)
        finally:
            for name, value in saved.items():
                if value is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = value

    # Screen: dropped. The helper's behaviour and its exact number of call sites are not in
    # the plan.
    def _dropped_failed_extraction_capture_error_does_not_hide_extraction_failure(self):
        import ast
        source = pathlib.Path('app.py').read_text()
        tree = ast.parse(source)
        helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'save_failed_capture')
        namespace = {'logger': types.SimpleNamespace(error=lambda message: None)}
        def failing_save(*args, **kwargs):
            raise RuntimeError('GCS_BUCKET_CAPTURES is required to save policy captures')
        namespace['save_policy_document'] = failing_save
        exec(compile(ast.Module(body=[helper], type_ignores=[]), 'app.py', 'exec'), namespace)
        self.assertEqual(namespace['save_failed_capture']('p1', 'pdf', b'x', ''), {})
        # Every extraction-failure branch uses the best-effort helper.
        self.assertEqual(source.count("save_failed_capture("), 5)


    def test_capture_ids_reach_stored_rule_and_job_rows(self):
        # Real insert_rule and update_processing_job against a recording fake engine.
        sqlalchemy = types.ModuleType('sqlalchemy')
        sqlalchemy.text = lambda sql: sql
        sqlalchemy.Engine = object
        package = types.ModuleType('database')
        package.__path__ = ['database']
        saved = {name: sys.modules.get(name) for name in ('sqlalchemy', 'database', 'database.models', 'database.cloudsql_client')}
        sys.modules['sqlalchemy'], sys.modules['database'] = sqlalchemy, package
        try:
            for name in ('models', 'cloudsql_client'):
                spec = importlib.util.spec_from_file_location(f'database.{name}', f'database/{name}.py')
                module = importlib.util.module_from_spec(spec)
                sys.modules[f'database.{name}'] = module
                spec.loader.exec_module(module)
            models, client_module = sys.modules['database.models'], sys.modules['database.cloudsql_client']
            executed = []
            class Result:
                def __init__(self, params):
                    self.params = params
                def mappings(self):
                    return self
                def first(self):
                    return {**self.params, 'id': 'row-1'}
                def scalar(self):
                    return 'job-1'
            class Conn:
                def __enter__(self):
                    return self
                def __exit__(self, *exc):
                    return False
                def execute(self, sql, params=None):
                    executed.append((sql, dict(params or {})))
                    return Result(params or {})
            client_class = next(value for value in vars(client_module).values()
                                if isinstance(value, type) and hasattr(value, 'insert_rule'))
            client = client_class.__new__(client_class)
            client.engine = types.SimpleNamespace(begin=Conn, connect=Conn)
            client._find_duplicate_rule = lambda rule: None
            client._serialize_row = lambda row: row
            rule = models.PayerRule(payer_name='P', payer_type='commercial', rule_type='frequency_limit',
                                    rule_summary='Max 4 units', conditions={}, actions={},
                                    source_id='source-1', capture_id='capture-1')
            # Screen: find the statement wherever it ran, and accept any parameter names.
            def statement(prefix):
                found = [(sql, params) for sql, params in executed if prefix in str(sql)]
                self.assertTrue(found, f'no {prefix} statement ran')
                return found[-1]
            client.insert_rule(rule)
            sql, params = statement('INSERT INTO payer_rules')
            self.assertIn('capture_id', sql)
            self.assertTrue({'source-1', 'capture-1'} <= {str(v) for v in params.values()})
            # Screen: the plan says the IDs reach "the job record" without saying when; accept them
            # written when the job is created or on a later status update.
            ids = {'source-1', 'capture-1'}
            def job_rows_carry_ids():
                return any(ids <= {str(v) for v in params.values()}
                           for sql, params in executed if 'rule_processing_jobs' in str(sql))
            job = models.ProcessingJob(job_type='pdf', source_type='pdf', source_location='doc.pdf',
                                       source_id='source-1', capture_id='capture-1')
            client.create_processing_job(job)
            if not job_rows_carry_ids():
                client.update_processing_job('job-1', 'pending', {'source_id': 'source-1', 'capture_id': 'capture-1'})
            self.assertTrue(job_rows_carry_ids(), 'no rule_processing_jobs statement carried both IDs')
        finally:
            for name, value in saved.items():
                if value is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = value


if __name__ == '__main__':
    unittest.main()
