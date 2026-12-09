#!/usr/bin/env python3
"""Real observer/engine processes, interrupted owners and repeat-free recovery."""
from __future__ import annotations
import contextlib
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('quality_fixture', Path(__file__).with_name('test-quality.py'))
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
sw, CLI = fixture.sw, fixture.CLI
FAKE = '''import json,os,sys,time
from pathlib import Path
task=sys.stdin.read().split('\\n\\n[SW 验收契约]',1)[0].split('\\n\\n[SW 结果协议]',1)[0].strip()
count=Path('runs.txt');count.write_text(str(int(count.read_text())+1) if count.exists() else '1')
print(json.dumps({'type':'session','sessionId':'recovered-native-session'}),flush=True)
if task=='orphan':
    Path('worker.ready').touch()
    while not Path('worker.release').exists():time.sleep(.03)
if task=='error-zero':print(json.dumps({'type':'error','message':'native turn failed'}),flush=True)
Path('a.txt').write_text('ok')
print(json.dumps({'type':'final','text':'DONE'}),flush=True)
if task=='failed-pass':sys.exit(7)
'''


class WorkerRecovery(unittest.TestCase):
    cli = fixture.Quality.cli
    wait = fixture.Quality.wait
    start = fixture.Quality.start
    cleanup_processes = fixture.Quality.cleanup_processes

    def setUp(self):
        fixture.Quality.setUp(self)
        executable = self.bin / 'dsh'
        executable.write_text('#!' + sys.executable + '\n' + FAKE); executable.chmod(0o755)

    def launch(self, *, job='orphan', verify='test -s a.txt', timeout=0, queue=False):
        if queue:
            self.cli('queue', 'add', 'orphan', '--job', job, '--cwd', str(self.cwd), '--verify', verify, '--max-attempts', '3')
            self.cli('queue', 'tick')
            parent = None
        else:
            parent = self.start('run', 'orphan', '--job', job, '--cwd', str(self.cwd), '--agent', 'dsh',
                                '--verify', verify, '--timeout', str(timeout), '--quiet')
        self.wait(lambda: (self.cwd / 'worker.ready').exists())
        d = self.h / 'jobs' / job
        meta = sw.load_meta(d)
        process = sw.load_json(d / 'r1/process.json'); self.groups.append(process)
        return d, parent, meta

    def kill_owner(self, meta, parent=None):
        if parent:
            parent.kill(); parent.wait(timeout=3)
        else:
            self.assertEqual(sw.process_started(meta['watcher_pid']), meta['watcher_started'])
            os.kill(meta['watcher_pid'], signal.SIGKILL)
        self.wait(lambda: not sw.job_alive(meta.get('watcher_pid')))

    def worker(self, result):
        return result['actions'][-1]

    def release(self, d):
        (self.cwd / 'worker.release').touch()
        self.wait(lambda: sw.worker_status(self.h, d, sw.load_meta(d))['state'] == 'ready_commit')

    def age(self, d, seconds=7200):
        old = time.time() - seconds
        stamp = datetime.fromtimestamp(old).astimezone().isoformat(timespec='seconds')
        meta = sw.load_meta(d)
        meta['updated'] = stamp
        meta['started'] = stamp
        if meta.get('rounds'):
            meta['rounds'][-1]['started'] = stamp
        sw.write_atomic(d / 'meta.json', json.dumps(meta, ensure_ascii=False, indent=2))
        paths = [d, d / 'meta.json', *d.glob('r*'), *d.glob('r*/events.jsonl')]
        for path in paths:
            try:
                os.utime(path, (old, old))
            except OSError:
                pass

    def continue_lost(self, job):
        self.cli('run', 'counter', '--job', job, '--cwd', str(self.cwd), '--agent', 'dsh',
                 '--verify', 'true', '--quiet')
        d = self.h / 'jobs' / job
        self.start('continue', job, 'orphan')
        self.wait(lambda: (self.cwd / 'worker.ready').exists())
        self.wait(lambda: len(sw.load_meta(d).get('rounds') or []) == 2)
        meta = sw.load_meta(d)
        self.assertEqual(meta['rounds'][-1]['kind'], 'continue')
        self.assertIsNone(meta['rounds'][-1]['exit'])
        watcher = meta.get('watcher_pid') or meta.get('launcher_pid')
        if watcher:
            try:
                os.kill(watcher, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process = sw.load_json(d / 'r2/process.json') or {}
        leader = meta.get('pid') or process.get('pid')
        if leader:
            try:
                os.killpg(leader, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(leader, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        engine = sw.load_json(d / 'r2/engine.json') or {}
        if engine.get('pid') and sw.job_alive(engine['pid']):
            try:
                os.kill(engine['pid'], signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.wait(lambda: not any(sw.job_alive(sw.load_meta(d).get(key))
                                  for key in ('pid', 'watcher_pid', 'launcher_pid')))
        self.age(d)
        return d

    def registry(self, job):
        path = self.h / 'registry.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
        return [row for row in rows if row.get('job') == job]

    def notices(self, job):
        return [row for row in self.cli('inbox', '--all')['notices'] if row.get('job') == job]

    def test_continue_round_lost_supervisor_settles_unknown_and_keeps_exit_null(self):
        d = self.continue_lost('continue-lost')
        result = self.cli('recover', d.name, '--apply')
        self.assertEqual(self.worker(result)['recovered'], 'orphan_round_settled')
        meta = sw.load_meta(d)
        self.assertEqual(meta['state'], 'settled')
        self.assertEqual(meta['outcome'], 'unknown')
        self.assertFalse(meta.get('worker_pending'))
        self.assertFalse(meta.get('quality_uncertain'))
        self.assertEqual(len(meta['rounds']), 2)
        rec = meta['rounds'][-1]
        self.assertIsNone(rec['exit'])
        self.assertEqual(rec['outcome'], 'unknown')
        self.assertEqual(rec['error'], sw.ORPHAN_WORKER_ERROR)
        settles = [row for row in self.registry(d.name)
                   if row.get('event') == 'settle' and row.get('round') == 2]
        self.assertEqual(len(settles), 1)
        self.assertEqual(settles[0]['reason'], 'orphan_round')
        self.assertIsNone(settles[0]['exit'])
        self.assertEqual(len([row for row in self.notices(d.name)
                              if row.get('kind') == 'job_settled' and row.get('round') == 2]), 1)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')

        again = self.cli('recover', d.name, '--apply')
        self.assertFalse(self.worker(again).get('recovered'))
        self.assertEqual(len([row for row in self.registry(d.name)
                              if row.get('event') == 'settle' and row.get('round') == 2]), 1)
        self.assertEqual(len([row for row in self.notices(d.name)
                              if row.get('kind') == 'job_settled' and row.get('round') == 2]), 1)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')

        ps = next(row for row in self.cli('ps', '--json') if row['job'] == d.name)
        self.assertEqual(ps['state'], 'settled')
        self.assertNotIn(d.name, [row['job'] for row in self.cli('list', '--state', 'running')])
        self.assertEqual(self.cli('brief', d.name, '--json')['state'], 'settled')
        with contextlib.redirect_stdout(io.StringIO()):
            sw.cmd_dashboard(types.SimpleNamespace(home=str(self.h), out=None, refresh=2, limit=60,
                                                   log_lines=10, serve=False, open=False))
        self.assertNotIn('data-state="running"', (self.h / 'dashboard.html').read_text())

        verdict = self.cli('verify', d.name)
        self.assertEqual(verdict['verdict'], 'pass')
        self.assertEqual(sw.load_meta(d)['state'], 'settled')
        self.assertEqual(sw.load_meta(d)['outcome'], 'unknown')
        self.cli('inbox', '--ack')
        self.cli('prune', '--days', '0')
        self.assertFalse(d.exists())

    def test_patrol_settles_the_same_lost_round_once_and_recover_does_not_republish(self):
        d = self.continue_lost('patrol-lost')
        rows = sw.patrol_tick(self.h, 600)
        settled = [row for row in rows if row.get('job') == d.name and row.get('phase') == 'orphan_round_settled']
        self.assertEqual(len(settled), 1)
        self.assertEqual(settled[0]['round'], 2)
        meta = sw.load_meta(d)
        self.assertEqual(meta['state'], 'settled')
        self.assertEqual(meta['outcome'], 'unknown')
        self.assertIsNone(meta['rounds'][-1]['exit'])
        self.assertEqual(meta['rounds'][-1]['error'], sw.ORPHAN_WORKER_ERROR)
        self.assertEqual(len([row for row in self.registry(d.name)
                              if row.get('event') == 'settle' and row.get('round') == 2]), 1)
        self.assertEqual(len([row for row in self.notices(d.name)
                              if row.get('kind') == 'job_settled' and row.get('round') == 2]), 1)
        result = self.cli('recover', d.name, '--apply')
        self.assertFalse(self.worker(result).get('recovered'))
        sw.patrol_tick(self.h, 600)
        self.assertEqual(len([row for row in self.registry(d.name)
                              if row.get('event') == 'settle' and row.get('round') == 2]), 1)
        self.assertEqual(len([row for row in self.notices(d.name)
                              if row.get('kind') == 'job_settled' and row.get('round') == 2]), 1)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')

    def test_pid_reuse_and_live_matching_identity_never_change_the_round(self):
        job = 'reuse'
        self.cli('run', 'counter', '--job', job, '--cwd', str(self.cwd), '--agent', 'dsh',
                 '--verify', 'true', '--quiet')
        d = self.h / 'jobs' / job
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'])
        self.children.append(unrelated)
        actual = sw.process_started(unrelated.pid)
        meta = sw.load_meta(d)
        n = len(meta['rounds']) + 1
        (d / f'r{n}').mkdir()
        meta['rounds'].append({'n': n, 'kind': 'continue', 'task': 'lost', 'dir': str(d / f'r{n}'),
                               'started': sw.now(), 'exit': None})
        meta.update(state='running', outcome=None, pid=unrelated.pid, pgid=unrelated.pid,
                    process_started='a different process start', watcher_pid=None, launcher_pid=None)
        meta.pop('watcher_started', None)
        meta.pop('launcher_started', None)
        sw.write_atomic(d / 'meta.json', json.dumps(meta, ensure_ascii=False, indent=2))
        self.age(d)

        result = self.cli('recover', d.name, '--apply', code=3)
        self.assertEqual(self.worker(result)['state'], 'unknown')
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])
        self.assertIsNone(unrelated.poll())
        sw.patrol_tick(self.h, 0)
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])

        meta = sw.load_meta(d)
        meta['process_started'] = actual
        sw.write_atomic(d / 'meta.json', json.dumps(meta, ensure_ascii=False, indent=2))
        sw.patrol_tick(self.h, 0)
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])
        self.assertIsNone(unrelated.poll())

    def test_concurrent_orphan_recovery_settles_once_without_a_model_round(self):
        d = self.continue_lost('double-recover')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli('recover', d.name, '--apply'), range(2)))
        self.assertEqual(sum(bool(self.worker(result).get('recovered')) for result in results), 1)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')
        self.assertEqual(len(sw.load_meta(d)['rounds']), 2)
        self.assertEqual(sw.load_meta(d)['state'], 'settled')
        self.assertEqual(sw.load_meta(d)['outcome'], 'unknown')
        self.assertEqual(len([row for row in self.registry(d.name)
                              if row.get('event') == 'settle' and row.get('round') == 2]), 1)
        self.assertEqual(len([row for row in self.notices(d.name)
                              if row.get('kind') == 'job_settled' and row.get('round') == 2]), 1)

    def test_existing_exit_and_live_gate_are_never_orphaned(self):
        job = 'existing-exit'
        self.cli('run', 'counter', '--job', job, '--cwd', str(self.cwd), '--agent', 'dsh',
                 '--verify', 'true', '--quiet')
        d = self.h / 'jobs' / job
        meta = sw.load_meta(d)
        n = len(meta['rounds']) + 1
        (d / f'r{n}').mkdir()
        meta['rounds'].append({'n': n, 'kind': 'continue', 'task': 'lost', 'dir': str(d / f'r{n}'),
                               'started': sw.now(), 'exit': 0})
        meta.update(state='running', outcome=None, pid=99999999, pgid=99999999,
                    process_started='gone', watcher_pid=None, launcher_pid=None)
        sw.write_atomic(d / 'meta.json', json.dumps(meta, ensure_ascii=False, indent=2))
        self.age(d)
        self.cli('recover', d.name, '--apply', '--ack-uncertain', code=3)
        sw.patrol_tick(self.h, 0)
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        self.assertEqual(sw.load_meta(d)['rounds'][-1]['exit'], 0)
        self.assertEqual([row for row in self.registry(d.name)
                          if row.get('event') == 'settle' and row.get('round') == n], [])

        gate = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'])
        self.children.append(gate)
        meta = sw.load_meta(d)
        meta['rounds'][-1]['exit'] = None
        meta.update(pid=99999998, process_started='gone', verification_pid=gate.pid)
        sw.write_atomic(d / 'meta.json', json.dumps(meta, ensure_ascii=False, indent=2))
        self.age(d)
        status = self.cli('recover', d.name, '--apply', code=3)
        self.assertFalse(status['applied'])
        sw.patrol_tick(self.h, 0)
        current = sw.load_meta(d)
        self.assertEqual(current['state'], 'running')
        self.assertIsNone(current['rounds'][-1]['exit'])
        self.assertIsNone(gate.poll())
        self.assertEqual([row for row in self.registry(d.name)
                          if row.get('event') == 'settle' and row.get('round') == n], [])

    def test_live_process_group_descendant_prevents_orphan_settlement(self):
        d = self.continue_lost('group-alive')
        pidfile = self.root / 'group-child.pid'
        code = ("import pathlib,subprocess,sys;"
                "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
                "pathlib.Path(sys.argv[1]).write_text(str(p.pid))")
        leader = subprocess.Popen([sys.executable, '-c', code, str(pidfile)], start_new_session=True)
        try:
            leader.wait(timeout=5)
            self.wait(lambda: pidfile.exists())
            descendant = int(pidfile.read_text())
            meta = sw.load_meta(d)
            meta.update(state='running', outcome=None, pid=leader.pid, pgid=leader.pid,
                        process_started='gone', watcher_pid=None, watcher_started=None,
                        launcher_pid=None, launcher_started=None)
            record = {'v': 1, 'id': 'group-witness', 'pid': leader.pid, 'pgid': leader.pid,
                      'process_started': 'gone', 'state': 'running', 'cwd': str(self.cwd)}
            sw.write_atomic(d / 'r2/process.json', sw.canonical(record))
            sw.write_atomic(d / 'r2/engine.json', sw.canonical(record))
            sw.save_meta(d, meta)
            self.age(d)
            self.assertTrue(sw.service_alive(descendant))
            blocked = self.cli('recover', d.name, '--apply', code=3)
            self.assertEqual(self.worker(blocked)['state'], 'orphan_active')
            self.assertEqual(sw.load_meta(d)['state'], 'running')
            self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])
            rows = sw.patrol_tick(self.h, 0)
            self.assertFalse([row for row in rows if row.get('job') == d.name
                              and row.get('phase') == 'orphan_round_settled'])
            self.assertEqual(sw.load_meta(d)['state'], 'running')
            self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])

            os.killpg(leader.pid, signal.SIGKILL)
            self.wait(lambda: not sw.job_alive(descendant))
            self.age(d)
            result = self.cli('recover', d.name, '--apply')
            self.assertEqual(self.worker(result)['recovered'], 'orphan_round_settled')
            settled = sw.load_meta(d)
            self.assertEqual(settled['state'], 'settled')
            self.assertEqual(settled['outcome'], 'unknown')
            self.assertIsNone(settled['rounds'][-1]['exit'])
        finally:
            try:
                os.killpg(leader.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def test_queue_pending_and_held_rounds_are_not_orphaned(self):
        for admission in ('pending', 'held'):
            with self.subTest(admission=admission):
                d = self.continue_lost('held-' + admission)
                meta = sw.load_meta(d)
                meta.update(state='queued', outcome=None, pid=None, pgid=None, process_started=None,
                            watcher_pid=None, watcher_started=None,
                            launcher_pid=None, launcher_started=None)
                meta['queue'] = {'admission': admission, 'batch': 'test', 'sequence': 1,
                                 'attempts': 0, 'needs_setup': False, 'depends_on': []}
                for name in ('process.json', 'engine.json'):
                    path = d / 'r2' / name
                    if path.exists():
                        path.unlink()
                sw.save_meta(d, meta)
                self.age(d)
                rows = sw.patrol_tick(self.h, 0)
                self.assertFalse([row for row in rows if row.get('job') == d.name
                                  and row.get('phase') == 'orphan_round_settled'])
                current = sw.load_meta(d)
                self.assertEqual(current['state'], 'queued')
                self.assertIsNone(current['rounds'][-1]['exit'])
                result = self.cli('recover', d.name, '--apply', code=3)
                self.assertFalse(self.worker(result).get('recovered'))
                self.assertEqual(sw.load_meta(d)['state'], 'queued')
                self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])

    def test_non_continue_round_is_not_orphaned(self):
        d = self.continue_lost('plain-run')
        meta = sw.load_meta(d)
        meta['rounds'][-1]['kind'] = 'run'
        meta.update(state='running', outcome=None, pid=None, pgid=None, process_started=None,
                    watcher_pid=None, watcher_started=None,
                    launcher_pid=None, launcher_started=None)
        for name in ('process.json', 'engine.json'):
            path = d / 'r2' / name
            if path.exists():
                path.unlink()
        sw.save_meta(d, meta)
        self.age(d)
        rows = sw.patrol_tick(self.h, 0)
        self.assertFalse([row for row in rows if row.get('job') == d.name
                          and row.get('phase') == 'orphan_round_settled'])
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        result = self.cli('recover', d.name, '--apply', code=3)
        self.assertFalse(self.worker(result).get('recovered'))
        self.assertEqual(sw.load_meta(d)['state'], 'running')
        self.assertIsNone(sw.load_meta(d)['rounds'][-1]['exit'])

    def test_live_orphan_keeps_execution_then_recovers_native_exit_and_gate_only(self):
        d, parent, meta = self.launch()
        self.kill_owner(meta, parent)
        blocked = self.cli('recover', d.name, '--apply', '--ack-uncertain', code=3)
        self.assertEqual(self.worker(blocked)['state'], 'orphan_active')
        self.assertFalse(blocked['applied'])
        sw.patrol_tick(self.h, 600); sw.patrol_tick(self.h, 600)
        notices = self.cli('inbox', '--all')['notices']
        self.assertEqual(sum(row['kind'] == 'worker_interrupted' for row in notices), 1)
        self.release(d)
        observed = self.cli('result', 'get', d.name)['execution']
        self.assertEqual(observed['exit'], 0); self.assertEqual(observed['observed_by'], 'worker_exit_witness')
        result = self.cli('recover', d.name, '--apply')
        self.assertEqual(self.worker(result)['recovered'], 'worker_facts_restored')
        recovered = sw.load_meta(d)
        self.assertEqual(recovered['outcome'], 'ok'); self.assertEqual(recovered['state'], 'settled')
        self.assertEqual(recovered['session_id'], 'recovered-native-session')
        self.assertIn('verify', recovered['quality_uncertain'])
        self.cli('verify', d.name)
        self.cli('verify', d.name, '--check')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.assertEqual(len(sw.load_meta(d)['rounds']), 1)
        self.assertEqual(self.worker(self.cli('recover', d.name))['state'], 'none')

    def test_observer_loss_never_turns_final_text_into_an_exit_fact(self):
        d, parent, meta = self.launch()
        os.kill(meta['pid'], signal.SIGKILL)
        self.wait(lambda: parent.poll() is not None)
        self.assertNotEqual(parent.returncode, 0)
        blocked = self.cli('recover', d.name, '--apply', '--ack-uncertain', code=3)
        self.assertEqual(self.worker(blocked)['state'], 'orphan_active')
        (self.cwd / 'worker.release').touch()
        self.wait(lambda: not sw.worker_process_busy(d, sw.load_meta(d)))
        result = self.cli('recover', d.name, '--apply', '--ack-uncertain')
        self.assertEqual(self.worker(result)['recovered'], 'worker_interruption_recorded')
        recovered = sw.load_meta(d)
        self.assertEqual(recovered['outcome'], 'unknown')
        self.assertIsNone(recovered['rounds'][0]['exit'])
        self.assertEqual((self.cwd / 'a.txt').read_text(), 'ok')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.cli('continue', d.name, 'inspect', code=2)

    def test_witness_retains_timeout_after_supervisor_is_killed(self):
        d, parent, meta = self.launch(timeout=1)
        self.kill_owner(meta, parent)
        self.wait(lambda: sw.worker_status(self.h, d, sw.load_meta(d))['state'] == 'ready_commit')
        result = self.cli('recover', d.name, '--apply')
        self.assertEqual(self.worker(result)['observation']['execution']['outcome'], 'timeout')
        self.assertEqual(sw.load_meta(d)['outcome'], 'timeout')
        self.assertNotEqual(self.cli('result', 'get', d.name)['execution']['exit'], 0)

    def test_cancel_stops_orphan_engine_after_observer_loss_without_fake_exit(self):
        d, parent, meta = self.launch()
        os.kill(meta['pid'], signal.SIGKILL)
        self.wait(lambda: parent.poll() is not None)
        self.cli('cancel', d.name)
        self.wait(lambda: not sw.worker_process_busy(d, sw.load_meta(d)))
        self.cli('recover', d.name, '--apply')
        result = sw.load_meta(d)
        self.assertEqual(result['state'], 'canceled')
        self.assertFalse(result.get('worker_pending'))
        self.assertFalse(result.get('quality_uncertain'))
        self.assertIsNone(self.cli('result', 'get', d.name)['execution']['exit'])

    def test_post_exit_storage_failure_restores_current_gate_without_reexecution(self):
        original = sw.registry; fired = []
        def registry(h, event, meta, **extra):
            if event == 'settle' and not fired:
                fired.append(True); raise OSError('injected post-exit persistence failure')
            return original(h, event, meta, **extra)
        args = types.SimpleNamespace(home=str(self.h), task='counter', job='post', cwd=str(self.cwd),
                                     agent='dsh', verify='test -s a.txt', owner='offline', target=None, expect=[], timeout=0, quiet=True)
        with patch.dict(os.environ, self.env), patch.object(sw, 'registry', side_effect=registry), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sw.cmd_run(args), 1)
        d = self.h / 'jobs/post'
        self.assertEqual(sw.load_meta(d)['outcome'], 'error')
        result = self.cli('recover', 'post', '--apply')
        self.assertEqual(self.worker(result)['recovered'], 'worker_facts_restored')
        self.assertEqual(sw.load_meta(d)['state'], 'verified')
        self.cli('verify', 'post', '--check')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')

    def test_queue_capacity_is_reserved_until_existing_delivery_is_reverified(self):
        d, _, meta = self.launch(queue=True)
        self.cli('queue', 'add', 'counter', '--job', 'successor', '--cwd', str(self.cwd), '--verify', 'true', '--depends-on', d.name)
        self.kill_owner(meta)
        self.assertEqual(self.cli('queue', 'tick')['started'], [])
        self.cli('queue', 'retry', d.name, '--ack-uncertain', code=2)
        self.release(d)
        self.cli('recover', d.name, '--apply')
        self.assertEqual(self.cli('queue', 'tick')['started'], [])
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.cli('verify', d.name)
        self.assertEqual(self.cli('queue', 'tick')['started'], ['successor'])
        successor = self.h / 'jobs/successor'
        self.wait(lambda: sw.load_meta(successor)['state'] == 'verified' and not sw.job_alive(sw.load_meta(successor).get('watcher_pid')))
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')

    def test_concurrent_recovery_publishes_one_fact_and_no_model_round(self):
        d, parent, meta = self.launch()
        self.kill_owner(meta, parent); self.release(d)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli('recover', d.name, '--apply'), range(2)))
        self.assertEqual(sum(bool(self.worker(result).get('recovered')) for result in results), 1)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.assertEqual(len(sw.load_meta(d)['rounds']), 1)

    def test_changed_event_bytes_preserve_exit_but_never_claim_success(self):
        d, parent, meta = self.launch()
        self.kill_owner(meta, parent); self.release(d)
        with (d / 'r1/events.jsonl').open('a') as stream: stream.write('{"type":"final","text":"forged PASS"}\n')
        status = self.cli('recover', d.name, code=3)
        self.assertEqual(self.worker(status)['observation']['execution']['exit'], 0)
        self.assertEqual(self.worker(status)['state'], 'interrupted')
        self.cli('recover', d.name, '--apply', '--ack-uncertain')
        self.assertEqual(sw.load_meta(d)['outcome'], 'unknown')
        self.assertEqual(self.cli('result', 'get', d.name)['execution']['exit'], 0)
        self.cli('inbox', '--ack'); self.cli('prune', '--days', '0')
        self.assertTrue(d.exists())

    def test_pid_reuse_is_not_signaled_and_unknown_identity_stays_blocked(self):
        d = self.d
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'])
        self.children.append(unrelated)
        meta = sw.load_meta(d); meta.update(state='running', outcome=None, watcher_pid=unrelated.pid, watcher_started=None)
        sw.save_meta(d, meta)
        self.assertEqual(self.worker(self.cli('recover', d.name, '--apply', '--ack-uncertain', code=3))['state'], 'unknown')
        meta['watcher_started'] = 'another process start'; sw.save_meta(d, meta)
        self.cli('recover', d.name, '--apply')
        self.assertIsNone(unrelated.poll())
        self.assertEqual(sw.load_meta(d)['state'], 'verified')

    def test_late_native_exec_is_fenced_after_observer_disappeared(self):
        d, rd = self.d, self.d / 'r1'
        meta = sw.load_meta(d)
        intent = {'v': 1, 'id': 'late', 'job': meta['job'], 'round': 1, 'agent': 'dsh', 'cwd': meta['cwd'],
                  'timeout': 0, 'supervisor_pid': 99999999, 'supervisor_started': 'gone'}
        launch = {'v': 1, 'id': 'late-launch', 'worker': intent, 'cwd': meta['cwd'], 'argv': ['/bin/sh', '-c', 'touch late-native']}
        sw.write_atomic(rd / 'worker-intent.json', sw.canonical(intent)); sw.write_atomic(rd / 'launch.json', sw.canonical(launch))
        sw.write_atomic(rd / 'process.json', sw.canonical({**launch, 'state': 'exited', 'pid': 99999998, 'process_started': 'gone'}))
        sw.write_atomic(rd / 'engine.json', sw.canonical({**launch, 'state': 'starting'}))
        (rd / 'observed-exit.json').unlink()
        meta.update(state='running', outcome=None, watcher_pid=None, worker_pending=intent); sw.save_meta(d, meta)
        self.cli('recover', d.name, '--apply', '--ack-uncertain')
        self.cli('_exec', '--logs', str(rd), '--inner', code=125)
        self.assertFalse((self.cwd / 'late-native').exists())

    def test_zero_exit_native_error_and_nonzero_pass_text_remain_failures(self):
        self.cli('run', 'error-zero', '--cwd', str(self.cwd), '--agent', 'dsh', '--job', 'error', '--quiet', code=1)
        error = self.cli('result', 'get', 'error')['execution']
        self.assertEqual(error['exit'], 0); self.assertEqual(error['outcome'], 'error')
        self.cli('run', 'failed-pass', '--cwd', str(self.cwd), '--agent', 'dsh', '--job', 'failed', '--verify', 'true', '--quiet', code=1)
        failed = self.cli('result', 'get', 'failed')['execution']
        self.assertEqual(failed['exit'], 7); self.assertEqual(failed['outcome'], 'failed')

    def test_legacy_observed_exit_can_recover_without_repeating_worker(self):
        d, rd = self.d, self.d / 'r1'
        for name in ('worker-intent.json', 'launch.json', 'observed-exit.json', 'process.json', 'engine.json', 'supervision.json'):
            (rd / name).unlink(missing_ok=True)
        receipt = sw.load_json(d / 'verdict.json'); receipt.pop('operation', None)
        sw.write_atomic(d / 'verdict.json', sw.canonical(receipt))
        meta = sw.load_meta(d); meta.update(state='running', outcome=None, watcher_pid=None)
        meta.pop('worker_pending', None); sw.save_meta(d, meta)
        self.cli('recover', d.name, '--apply')
        self.assertEqual(sw.load_meta(d)['outcome'], 'ok')
        self.assertIn('verify', sw.load_meta(d)['quality_uncertain'])
        self.cli('verify', d.name)
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')

    def test_missing_engine_has_no_native_exit_code(self):
        (self.bin / 'dsh').unlink(); self.env['PATH'] = str(self.bin)
        self.cli('run', 'counter', '--cwd', str(self.cwd), '--agent', 'dsh', '--job', 'missing', '--quiet', code=1)
        result = self.cli('result', 'get', 'missing')['execution']
        self.assertEqual(result['state'], 'not_started')
        self.assertEqual(result['outcome'], 'error')
        self.assertIsNone(result['exit'])
        self.assertFalse(result['native_started'])

    def test_event_reconstruction_preserves_supported_engine_formats(self):
        formats = {
            'dsh': [{'type':'session','sessionId':'SID'}, {'type':'final','text':'DONE'}],
            'codex': [{'type':'thread.started','thread_id':'SID'}, {'type':'item.completed','item':{'type':'agent_message','text':'DONE'}}],
            'claude': [{'type':'system','subtype':'init','session_id':'SID'}, {'type':'result','result':'DONE'}],
            'opencode': [{'type':'text','sessionID':'SID','part':{'text':'DONE'}}],
            'agy': [{'event':'init','conversation_id':'SID'}, {'event':'result','result':{'response':'DONE','status':'SUCCESS'}}],
        }
        path = self.root / 'format.jsonl'
        for agent, events in formats.items():
            with self.subTest(agent=agent):
                path.write_text(''.join(json.dumps(event)+'\n' for event in events))
                self.assertEqual(sw.worker_event_summary(path, agent), {'text':'DONE','session':'SID','error':None})

    def test_reconstructed_reply_limit_counts_utf8_bytes(self):
        path = self.root / 'large-unicode.jsonl'
        event = {'event':'step_update','step_update':{'step_type':'agent_response','state':'ACTIVE','text_delta':'字' * 200000}}
        with path.open('w') as stream:
            for _ in range(15): stream.write(json.dumps(event, ensure_ascii=False) + '\n')
        with self.assertRaisesRegex(ValueError, '8 MiB'):
            sw.worker_event_summary(path, 'agy')


if __name__ == '__main__': unittest.main()
