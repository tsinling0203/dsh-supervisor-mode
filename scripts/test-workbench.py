#!/usr/bin/env python3
"""Real read-only HTTP workbench pages, owner boundaries and execution facts."""
from __future__ import annotations
import importlib.util
import json
import os
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

spec = importlib.util.spec_from_file_location('service_fixture', Path(__file__).with_name('test-service.py'))
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
sw = fixture.sw


class Workbench(unittest.TestCase):
    setUp = fixture.Service.setUp
    stop = fixture.Service.stop
    start = fixture.Service.start
    cli = fixture.Service.cli

    def job(self, name, owner='mine', **fields):
        d = self.h / 'jobs' / name; d.mkdir(parents=True)
        meta = {'job': name, 'owner': owner, 'state': 'settled', 'outcome': 'ok', 'task': 'read evidence',
                'created': '2026-12-03T00:00:00+00:00', 'cwd': str(self.h), 'rounds': [], **fields}
        sw.save_meta(d, meta)
        return d, meta

    def fetch(self, port, path, **params):
        url = 'http://127.0.0.1:%s%s?%s' % (port, path, urllib.parse.urlencode(params))
        try:
            with urllib.request.urlopen(url, timeout=5) as response: return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error: return error.code, json.load(error)

    def test_keyset_pages_stable_across_new_jobs_and_metadata_edits(self):
        for i in range(51): self.job('j%03d' % i)
        self.job('foreign', owner='prefix-mine')
        first = sw.build_overview(self.h, owner='mine', limit=20)
        self.assertEqual(first['counts']['total'], 51)
        self.assertEqual(len(first['jobs']), 20)
        ids = [j['job'] for j in first['jobs']]
        self.job('new', created='2026-12-03T12:00:00+00:00')
        os.utime(self.h / 'jobs/j000', None)
        page = first
        while page['page']['has_more']:
            page = sw.build_overview(self.h, owner='mine', limit=20, cursor=page['page']['next_cursor'])
            ids.extend(j['job'] for j in page['jobs'])
        self.assertEqual(len(ids), 51); self.assertEqual(len(set(ids)), 51)
        self.assertNotIn('new', ids); self.assertNotIn('foreign', ids)

    def test_counts_cover_all_pages_and_unknown_metrics(self):
        for i in range(25): self.job('j%03d' % i, state='verified', verdict={'verdict': 'pass'})
        self.job('old-failure', created='2025-01-01T00:00:00+00:00', outcome='failed')
        self.job('uncertain', quality_uncertain={'worker': {'state': 'unknown'}})
        view = sw.build_overview(self.h, owner='mine', limit=1)
        self.assertEqual(view['counts']['failed'], 1)
        self.assertEqual(view['counts']['verified'], 25)
        self.assertEqual(view['counts']['uncertain'], 1)
        self.assertIsNone(view['metrics']['tokens']); self.assertIsNone(view['metrics']['cost'])

    def test_cursor_owner_binding_invalid_bounds_and_archived_exclusion(self):
        self.job('a'); self.job('b'); self.job('hidden', archived=True)
        page = sw.build_overview(self.h, owner='mine', limit=1)
        for owner, cursor in [('other', page['page']['next_cursor']), ('mine', '[]'), ('mine', 'x' * 2049)]:
            with self.assertRaises(ValueError): sw.build_overview(self.h, owner=owner, cursor=cursor)
        for limit in (0, 81):
            with self.assertRaises(ValueError): sw.build_overview(self.h, limit=limit)
        self.assertEqual(page['counts']['total'], 2)

    def test_numeric_round_tail_is_bounded(self):
        d, _ = self.job('rounds')
        for n in (2, 10):
            (d / ('r%d' % n)).mkdir()
            (d / ('r%d' % n) / 'mirror.log').write_text('x' * 100000 + '\nround %d\n' % n)
            (d / ('r%d' % n) / 'events.jsonl').write_text(json.dumps({'type': 'final', 'text': 'round %d' % n}) + '\n[]\n')
        self.assertEqual(sw._mirror_tail(d), ['round 10'])
        self.assertEqual(sw.last_round_activity(d)[1], 'round 10')

    def test_job_details_retain_native_failure_separate_from_report(self):
        d, meta = self.job('facts', rounds=[{'exit': 7, 'ended': sw.now()}])
        (d / 'r1').mkdir()
        sw.write_atomic(d / 'r1/report.json', json.dumps({'report': {'status': 'pass'}}))
        sw.write_atomic(d / 'r1/execution.json', json.dumps({'job': 'facts', 'round': 1, 'source': 'worker_process', 'exit': 7}))
        before = (d / 'meta.json').read_bytes()
        result = sw.job_view(self.h, 'facts', owner='mine')
        self.assertEqual(result['execution']['exit'], 7)
        self.assertEqual(result['report']['report']['status'], 'pass')
        self.assertEqual((d / 'meta.json').read_bytes(), before)
        self.assertEqual(len(sw.load_meta(d)['rounds']), 1)

    def test_missing_exit_and_bad_round_never_fabricate_success(self):
        self.job('unstarted')
        self.assertIsNone(sw.job_view(self.h, 'unstarted')['execution'])
        with self.assertRaises(ValueError): sw.job_view(self.h, 'unstarted', number=1)
        d, _ = self.job('missing', rounds=[{}]); (d / 'r1').mkdir()
        self.assertIsNone(sw.job_view(self.h, 'missing')['execution']['exit'])

    def test_historical_round_does_not_borrow_current_pending_operations(self):
        self.job('history', rounds=[{}, {}], quality_uncertain={'worker': {'state': 'unknown'}})
        self.assertEqual(sw.job_view(self.h, 'history', number=1)['pending'], {})
        self.assertIn('worker', sw.job_view(self.h, 'history', number=2)['pending']['quality_uncertain'])

    def test_queue_detail_explains_dependency_block_without_admitting(self):
        self.cli('queue', 'add', 'parent', '--job', 'parent', '--cwd', str(self.h), '--verify', 'true', '--owner', 'mine')
        self.cli('queue', 'add', 'child', '--job', 'child', '--cwd', str(self.h), '--verify', 'true', '--owner', 'mine', '--depends-on', 'parent', '--priority', 'P0')
        before = (self.h / 'jobs/child/meta.json').read_bytes()
        result = sw.job_view(self.h, 'child', owner='mine')
        self.assertEqual(result['queue']['priority'], 'P0')
        self.assertIn('parent', result['queue']['reason'])
        self.assertEqual(result['queue']['state'], 'waiting')
        self.assertEqual((self.h / 'jobs/child/meta.json').read_bytes(), before)
        self.assertEqual(result['rounds'], 0)

    def test_detail_rejects_out_of_scope_traversal_symlink_and_oversize(self):
        d, _ = self.job('detail', rounds=[{}]); (d / 'r1').mkdir()
        with self.assertRaises(ValueError): sw.job_view(self.h, 'detail', owner='other')
        with self.assertRaises(ValueError): sw.job_view(self.h, '../detail')
        (self.h / 'jobs/alias').symlink_to(d, target_is_directory=True)
        with self.assertRaises(ValueError): sw.job_view(self.h, 'alias')
        (d / 'r1/report.json').write_bytes(b'x' * (2 * 1024 * 1024 + 1))
        with self.assertRaises(ValueError): sw.job_view(self.h, 'detail')

    def test_http_pages_owner_details_and_bad_requests_have_json_errors(self):
        self.job('first'); self.job('second'); self.job('foreign', owner='other')
        port = self.start()['port']
        code, page = self.fetch(port, '/overview.json', owner='mine', limit=1)
        self.assertEqual(code, 200); self.assertEqual(page['counts']['total'], 2)
        code, second = self.fetch(port, '/overview.json', owner='mine', limit=1, cursor=page['page']['next_cursor'])
        self.assertEqual(code, 200); self.assertNotEqual(page['jobs'][0]['job'], second['jobs'][0]['job'])
        for path, params in [('/overview.json', {'limit': 81}), ('/overview.json', {'cursor': 'bad'}),
                             ('/job.json', {'job': '../bad'}), ('/job.json', {'job': 'foreign', 'owner': 'mine'}),
                             ('/job.json', {'job': 'first', 'round': 5})]:
            code, error = self.fetch(port, path, **params)
            self.assertEqual(code, 400); self.assertIn('error', error)
        self.assertEqual(self.fetch(port, '/job.json', job='first', owner='mine')[0], 200)

    def test_http_events_begin_at_retained_history_and_do_not_consume(self):
        self.job('events')
        for i in range(4): sw.append_jsonl(self.h / 'registry.jsonl', {'event': 'test', 'job': 'events', 'owner': 'mine', 'n': i})
        sw.agent_init_offset(self.h)
        before = (self.h / 'agent.offset').read_bytes()
        sw.history_compact(self.h, apply=True)
        port = self.start()['port']
        code, first = self.fetch(port, '/events.json', job='events', owner='mine', cursor='first', limit=2)
        self.assertEqual(code, 200); self.assertEqual(len(first['events']), 2)
        code, second = self.fetch(port, '/events.json', job='events', owner='mine', cursor=first['cursor'], limit=2)
        self.assertEqual(code, 200); self.assertEqual(second['events'][-1]['n'], 3)
        self.assertEqual((self.h / 'agent.offset').read_bytes(), before)


if __name__ == '__main__': unittest.main()
