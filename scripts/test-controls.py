#!/usr/bin/env python3
"""Authenticated panel dispatcher: scope, admission guards and durable replay."""
from __future__ import annotations
import importlib.util
import io
import json
import subprocess
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('fixture', Path(__file__).with_name('test-quality.py'))
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
sw, CLI = fixture.sw, fixture.CLI

class Controls(unittest.TestCase):
    setUp = fixture.Quality.setUp
    cli = fixture.Quality.cli
    wait = fixture.Quality.wait
    cleanup_processes = fixture.Quality.cleanup_processes

    def payload(self, action, **extra):
        meta = sw.load_meta(self.d)
        return dict(id=uuid.uuid4().hex, job=meta['job'], owner=meta['owner'], token=sw.panel_token(meta), action=action, **extra)

    def submit(self, payload, code=0):
        result = subprocess.run([sys.executable, str(CLI), '_panel'], input=json.dumps(payload), env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout) if code == 0 else result.stderr

    def complete(self):
        self.wait(lambda: (sw.load_json(self.d / 'panel.json') or {}).get('state') in ('complete', 'error'), timeout=12)
        return sw.load_json(self.d / 'panel.json')

    def test_verify_background_and_replay_never_reruns(self):
        payload = self.payload('verify'); first = self.submit(payload)
        self.assertEqual(first['state'], 'accepted')
        record = self.complete(); self.assertEqual(record['state'], 'complete'); self.assertEqual(record['result']['verdict'], 'pass')
        attempts = len(list((self.d / 'r1/quality').glob('verify-*')))
        self.assertEqual(self.submit(payload)['id'], first['id'])
        self.assertEqual(len(list((self.d / 'r1/quality').glob('verify-*'))), attempts)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')

    def test_review_uses_existing_dsh_path_and_exposes_completion(self):
        self.submit(self.payload('review')); record = self.complete()
        self.assertEqual(record['state'], 'complete'); self.assertEqual(record['exit'], 0)
        self.assertEqual((self.root / 'reviews').read_text(), '1')
        controls = sw.job_view(self.h, 'quality')['controls']
        self.assertEqual(controls['operation']['state'], 'complete')
        self.assertNotIn('payload', controls['operation'])
        record.update(state='running', pid=None, process_started=None)
        sw.write_atomic(self.d/'panel.json', sw.canonical(record))
        self.assertEqual(sw.job_view(self.h, 'quality')['controls']['operation']['state'], 'uncertain')

    def test_continue_starts_exactly_one_new_round(self):
        payload = self.payload('continue', message='counter'); self.submit(payload); self.complete(); self.submit(payload)
        self.wait(lambda: len(sw.load_meta(self.d)['rounds']) == 2 and sw.load_meta(self.d)['state'] == 'verified')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.wait(lambda: not sw.job_alive(sw.load_meta(self.d).get('pid')))
        self.assertIsNone(sw.job_view(self.h, 'quality', number=1)['controls'])

    def test_wrong_owner_stale_token_and_id_conflicts_are_refused(self):
        payload = self.payload('verify')
        self.submit(dict(payload, owner='foreign'), code=2)
        self.submit(dict(payload, token='0' * 64), code=2)
        self.submit(payload); self.complete()
        self.assertIn('conflict', self.submit(dict(payload, action='review'), code=2))
        self.assertFalse((self.root / 'reviews').exists())

    def test_unknown_actions_and_extra_parameters_never_execute(self):
        for extra in ({'action':'run'}, {'cmd':'touch bad'}, {'message':'injected'}, {'job':'../elsewhere'}):
            self.submit(dict(self.payload('verify'), **extra), code=2)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')

    def test_gate_failure_is_a_completed_failed_verdict(self):
        meta=sw.load_meta(self.d);meta['verify_cmd']='false';sw.save_meta(self.d,meta)
        self.submit(self.payload('verify'));record=self.complete()
        self.assertEqual(record['state'],'complete');self.assertEqual(record['exit'],1)
        self.assertEqual(record['result']['verdict'],'fail')

    def test_admission_rechecks_token_under_existing_job_lock(self):
        payload=self.payload('verify');meta=sw.load_meta(self.d);meta['task']='changed';sw.save_meta(self.d,meta)
        with patch.object(sw,'_PANEL_GUARD',payload):
            with self.assertRaisesRegex(ValueError,'改变'):
                sw.main(['--home',str(self.h),'verify','quality'])
        self.assertEqual(sw.load_meta(self.d)['state'],'verified')

    def test_acknowledgement_is_scoped_and_does_not_ack_new_notices(self):
        controls=sw.job_view(self.h,'quality')['controls'];ids=controls['notice_ids'];self.assertTrue(ids)
        payload=self.payload('ack',notice_ids=ids)
        meta=sw.load_meta(self.d)
        sw.put_notice(self.h,dict(id='later',owner=meta['owner'],job='quality',kind='later',ts=sw.now(),read=False))
        self.submit(payload);self.assertEqual(self.complete()['result']['acknowledged'],len(ids))
        page=sw.notice_page(self.h,meta['owner']);self.assertEqual([row['id'] for row in page['notices']],['later'])

    def test_ack_foreign_job_is_rejected_atomically(self):
        meta=sw.load_meta(self.d)
        sw.put_notice(self.h,dict(id='foreign',owner=meta['owner'],job='other',kind='test',ts=sw.now(),read=False))
        ids=sw.job_view(self.h,'quality')['controls']['notice_ids']
        self.submit(self.payload('ack',notice_ids=ids+['foreign']))
        self.assertEqual(self.complete()['state'],'error')
        self.assertEqual(len(sw.notice_page(self.h,meta['owner'])['notices']),len(ids)+1)

    def test_concurrent_same_request_admits_one_gate(self):
        payload=self.payload('verify');before=len(list((self.d/'r1/quality').glob('verify-*')))
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(self.submit,[payload,payload]))
        self.assertEqual(responses[0]['id'],responses[1]['id']);self.complete()
        self.assertEqual(len(list((self.d/'r1/quality').glob('verify-*'))),before+1)

    def test_cancel_stops_the_recorded_active_worker(self):
        fake=self.bin/'dsh'
        with fake.open('a') as stream:
            stream.write("\nPath('active.ready').touch()\nwhile not Path('release').exists():time.sleep(.05)\n")
        parent=fixture.Quality.start(self,'run','wait','--cwd',str(self.cwd),'--job','active','--verify','true','--quiet')
        self.wait(lambda:(self.cwd/'active.ready').exists())
        self.d=self.h/'jobs/active'
        self.submit(self.payload('cancel'));self.assertEqual(self.complete()['state'],'complete')
        self.assertEqual(sw.load_meta(self.d)['state'],'canceled')
        parent.wait(timeout=8)

    def test_queue_continuation_requeues_without_bypassing_scheduler(self):
        self.cli('queue','add','counter','--job','queued','--cwd',str(self.cwd),'--verify','true')
        self.cli('queue','tick')
        self.d=self.h/'jobs/queued'
        self.wait(lambda:sw.load_meta(self.d).get('state')=='verified')
        self.submit(self.payload('continue',message='counter'));self.assertEqual(self.complete()['state'],'complete')
        meta=sw.load_meta(self.d)
        self.assertEqual(meta['state'],'queued');self.assertEqual(meta['queue']['admission'],'pending')
        self.assertEqual(len(meta['rounds']),1)

    def test_ambiguous_launch_is_durable_and_never_replayed(self):
        payload=self.payload('review')
        stdin=type('Input',(),{'buffer':io.BytesIO(json.dumps(payload).encode())})()
        with patch.object(sw.sys,'stdin',stdin),patch.object(sw,'_spawn_bg',side_effect=ValueError('launch interrupted')):
            with self.assertRaisesRegex(ValueError,'interrupted'):sw.main(['--home',str(self.h),'_panel'])
        self.assertEqual(self.submit(payload)['state'],'uncertain')
        self.assertFalse((self.root / 'reviews').exists())

if __name__=='__main__':unittest.main()
