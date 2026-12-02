#!/usr/bin/env python3
"""Immutable gate attempts and recovery of interrupted completion actions."""
from __future__ import annotations
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

CLI = Path(__file__).resolve().parent.parent / 'bin' / 'sw'
sw = types.ModuleType('sw_quality_tests'); sw.__file__ = str(CLI)
exec(compile(CLI.read_text(), str(CLI), 'exec'), sw.__dict__)
FAKE = '''import json,os,sys,time
from pathlib import Path
task=sys.stdin.read()
if '严格的代码 reviewer' in task:
    count=Path(os.environ['TEST_REVIEW_COUNT']);count.write_text(str(int(count.read_text())+1) if count.exists() else '1')
    if Path('review.delay').exists():
        Path(os.environ['TEST_REVIEW_READY']).touch()
        while not Path(os.environ['TEST_REVIEW_RELEASE']).exists():time.sleep(.05)
    print(json.dumps({'type':'final','text':'VERDICT: PASS'}))
else:
    count=Path('runs.txt');count.write_text(str(int(count.read_text())+1) if count.exists() else '1')
    print(json.dumps({'type':'final','text':'DONE'}))
'''


class Quality(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.h = self.root / 'workers'; self.cwd = self.root / 'project'; self.cwd.mkdir()
        self.bin = self.root / 'bin'; self.bin.mkdir()
        fake = self.bin / 'dsh'; fake.write_text('#!' + sys.executable + '\n' + FAKE); fake.chmod(0o755)
        self.env = {**os.environ, 'SW_HOME': str(self.h), 'PATH': str(self.bin) + os.pathsep + os.environ.get('PATH', ''),
                    'TEST_REVIEW_COUNT': str(self.root / 'reviews'), 'TEST_REVIEW_READY': str(self.root / 'review.ready'),
                    'TEST_REVIEW_RELEASE': str(self.root / 'review.release')}
        self.children = []; self.groups = []
        self.addCleanup(self.cleanup_processes)
        self.cli('run', 'counter', '--cwd', str(self.cwd), '--agent', 'dsh', '--job', 'quality', '--verify', 'true', '--quiet')
        self.d = self.h / 'jobs' / 'quality'

    def cleanup_processes(self):
        for record in self.groups:
            try:
                sw.stop_worker(record)
            except (OSError, RuntimeError):
                pass
        for process in self.children:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, str(CLI), *args], env=self.env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout.splitlines()[-1] if args[0] == 'run' else result.stdout) if code in (0, 3) else result

    def wait(self, condition, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition(): return
            time.sleep(0.03)
        self.fail('condition did not become true')

    def start(self, *args):
        process = subprocess.Popen([sys.executable, str(CLI), *args], env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.children.append(process)
        return process

    def pending(self, kind):
        return sw.load_meta(self.d).get('verification_pending' if kind == 'verify' else 'review_pending')

    def crash_after_receipt(self):
        self.crash_publisher('verify')
        return Path(sw.load_meta(self.d)['verification_pending']['logs'])

    def crash_publisher(self, kind):
        source = 'import types,os;from pathlib import Path\nsw=types.ModuleType("crash");sw.__file__=' + repr(str(CLI)) + '\nexec(compile(Path(sw.__file__).read_text(),sw.__file__,"exec"),sw.__dict__)\n'
        source += 'original=sw.save_meta\ndef save(d,meta):\n'
        condition = 'meta.get("verification_pending") and (meta.get("verdict") or {}).get("operation")==meta["verification_pending"]["id"]' if kind == 'verify' else '(meta.get("review") or {}).get("operation")'
        source += '    if ' + condition + ': os._exit(23)\n    return original(d,meta)\nsw.save_meta=save\n'
        source += 'h=Path(' + repr(str(self.h)) + ');d=Path(' + repr(str(self.d)) + ')\n'
        source += 'sw.run_verify(h,d,sw.load_meta(d),"echo gate >> gate-count",[])' if kind == 'verify' else 'sw.cmd_review(types.SimpleNamespace(home=str(h),job="quality",agent="dsh",model=None,effort=None,prompt=None,bg=False))'
        result = subprocess.run([sys.executable, '-c', source], env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 23, result.stdout + result.stderr)

    def test_repeated_gate_attempts_preserve_raw_output_and_receipts(self):
        self.cli('verify', 'quality', '--cmd', 'printf first')
        first = sw.load_json(self.d / 'verdict.json'); logs = Path(first['logs'])
        original = (logs / 'verdict.json').read_bytes()
        self.cli('verify', 'quality', '--cmd', 'printf second')
        second = sw.load_json(self.d / 'verdict.json')
        self.assertNotEqual(first['logs'], second['logs'])
        self.assertEqual((logs / 'stdout.log').read_text(), 'first')
        self.assertEqual((logs / 'verdict.json').read_bytes(), original)
        self.assertEqual(Path(second['logs']).joinpath('stdout.log').read_text(), 'second')
        self.assertEqual(self.cli('result', 'get', 'quality')['verification']['operation'], second['operation'])
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')

    def test_live_orphan_gate_blocks_recovery_until_exit_then_requires_ack(self):
        command = 'touch gate.ready; while [ ! -f release ]; do sleep .05; done; printf done'
        parent = self.start('verify', 'quality', '--cmd', command)
        self.wait(lambda: (self.cwd / 'gate.ready').exists())
        logs = Path(self.pending('verify')['logs']); record = sw.load_json(logs / 'process.json'); self.groups.append(record)
        active = self.cli('recover', 'quality', '--apply', code=3)
        self.assertFalse(active['applied'])
        self.assertEqual(active['actions'][0]['state'], 'active')
        parent.kill(); parent.wait(timeout=3)
        sw.patrol_tick(self.h, 600); sw.patrol_tick(self.h, 600)
        notices = self.cli('inbox', '--all')['notices']
        self.assertEqual(sum(row['kind'] == 'quality_interrupted' for row in notices), 1)
        status = self.cli('recover', 'quality', '--apply', '--ack-uncertain', code=3)
        self.assertEqual(status['actions'][0]['state'], 'orphan_active')
        self.assertFalse(status['applied'])
        self.assertIsNotNone(self.pending('verify'))
        (self.cwd / 'release').touch()
        self.wait(lambda: sw.action_process_state(sw.load_json(logs / 'process.json')) == 'gone')
        self.cli('recover', 'quality', '--apply', code=3)
        self.assertIsNotNone(self.pending('verify'))
        recovered = self.cli('recover', 'quality', '--apply', '--ack-uncertain')
        self.assertEqual(recovered['actions'][0]['recovered'], 'interruption_recorded')
        self.assertEqual(sw.load_meta(self.d)['verdict']['verdict'], 'unknown')
        self.cli('continue', 'quality', 'again', code=2)
        self.cli('verify', 'quality', '--cmd', 'true')
        self.cli('verify', 'quality', '--check')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')
        self.assertEqual((logs / 'stdout.log').read_text(), 'done')

    def test_completed_receipt_recovery_commits_without_reexecuting_gate(self):
        logs = self.crash_after_receipt()
        diagnosis = self.cli('recover', 'quality')
        self.assertEqual(diagnosis['actions'][0]['state'], 'ready_commit')
        self.assertIsNotNone(self.pending('verify'))
        with patch.object(sw, 'execute_gate', side_effect=AssertionError('recovery ran a gate')):
            result = sw.recover_quality(self.h, self.d, apply=True)
        self.assertEqual(result['actions'][0]['recovered'], 'receipt_committed')
        self.assertIsNone(self.pending('verify'))
        self.assertEqual((self.cwd / 'gate-count').read_text(), 'gate\n')
        self.assertTrue((logs / 'recovery.json').exists())
        self.cli('verify', 'quality', '--check')

    def test_stale_receipt_cannot_be_promoted(self):
        self.crash_after_receipt()
        (self.cwd / 'after-crash').write_text('changed')
        status = self.cli('recover', 'quality', '--apply', code=3)
        self.assertEqual(status['actions'][0]['state'], 'interrupted')
        self.assertIsNotNone(self.pending('verify'))
        self.cli('recover', 'quality', '--apply', '--ack-uncertain')
        self.cli('verify', 'quality', '--check', code=1)

    def test_damaged_receipt_and_forged_success_never_promote_pass(self):
        logs = self.crash_after_receipt()
        receipt = sw.load_json(logs / 'verdict.json')
        receipt['exit'] = 7
        actual = sw.load_json(logs / 'gate-result.json'); actual['exit'] = 7
        sw.write_atomic(logs / 'verdict.json', sw.canonical(receipt))
        sw.write_atomic(logs / 'gate-result.json', sw.canonical(actual))
        self.assertEqual(self.cli('recover', 'quality', code=3)['actions'][0]['state'], 'interrupted')
        (logs / 'verdict.json').write_text('{broken')
        self.assertEqual(self.cli('recover', 'quality', code=3)['actions'][0]['state'], 'interrupted')
        self.cli('recover', 'quality', '--apply', '--ack-uncertain')
        self.assertEqual(sw.load_meta(self.d)['verdict']['verdict'], 'unknown')
        self.cli('inbox', '--ack')
        self.cli('prune', '--days', '0')
        self.assertTrue(self.d.exists())

    def test_concurrent_recovery_only_commits_once(self):
        self.crash_after_receipt()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli('recover', 'quality', '--apply'), range(2)))
        self.assertEqual(sum(bool(row.get('recovered')) for result in results for row in result['actions']), 1)
        self.assertEqual((self.cwd / 'gate-count').read_text(), 'gate\n')

    def test_late_exec_is_fenced_before_business_code(self):
        meta = sw.load_meta(self.d); logs = sw.attempt_dir(self.d, meta, 'verify')
        pending = {'kind': 'verify', 'id': logs.name, 'pid': 99999999, 'process_started': 'gone', 'round': 1,
                   'logs': str(logs), 'cmd': 'false', 'expect': []}
        sw.write_atomic(logs / 'operation.json', sw.canonical(pending))
        launch = {'v': 1, 'id': 'test', 'argv': ['/bin/sh', '-c', 'touch should-not-run'], 'cwd': str(self.cwd)}
        sw.write_atomic(logs / 'launch.json', sw.canonical(launch))
        sw.write_atomic(logs / 'process.json', sw.canonical({**launch, 'state': 'starting'}))
        meta.update(verification_pid=99999999, verification_pending=pending); sw.save_meta(self.d, meta)
        self.cli('recover', 'quality', '--apply', '--ack-uncertain')
        self.cli('_exec', '--logs', str(logs), code=125)
        self.assertFalse((self.cwd / 'should-not-run').exists())

    def test_orphan_review_requires_inspection_and_explicit_review_only_retry(self):
        (self.cwd / 'review.delay').touch()
        parent = self.start('review', 'quality')
        self.wait(lambda: (self.root / 'review.ready').exists())
        logs = Path(self.pending('review')['logs']); self.groups.append(sw.load_json(logs / 'process.json'))
        parent.kill(); parent.wait(timeout=3)
        status = self.cli('recover', 'quality', '--apply', '--ack-uncertain', code=3)
        self.assertEqual(status['actions'][1]['state'], 'orphan_active')
        (self.root / 'review.release').touch()
        self.wait(lambda: sw.action_process_state(sw.load_json(logs / 'process.json')) == 'gone')
        self.cli('recover', 'quality', '--apply', '--ack-uncertain')
        self.assertEqual(sw.load_meta(self.d)['review']['verdict'], 'unknown')
        self.cli('review', 'quality')
        self.assertFalse(sw.load_meta(self.d).get('quality_uncertain'))
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')

    def test_review_receipt_can_be_committed_without_second_model_call(self):
        self.crash_publisher('review')
        self.assertEqual(self.cli('recover', 'quality')['actions'][1]['state'], 'ready_commit')
        self.cli('recover', 'quality', '--apply')
        self.assertEqual(sw.load_meta(self.d)['review']['verdict'], 'pass')
        self.assertEqual((self.root / 'reviews').read_text(), '1')

    def test_baseline_and_repeated_origin_gates_retain_all_attempts(self):
        self.cli('run', 'counter', '--cwd', str(self.cwd), '--agent', 'dsh', '--job', 'isolated',
                 '--verify', 'printf gate', '--baseline', '--isolate', 'copy', '--quiet')
        job = self.h / 'jobs' / 'isolated'
        baseline = sw.load_json(job / 'baseline-verdict.json')['logs']
        self.cli('apply', 'isolated', '--apply', '--verify-origin')
        first = sw.load_json(job / 'integration.json')['verification']['logs']
        self.cli('apply', 'isolated', '--apply', '--verify-origin')
        second = sw.load_json(job / 'integration.json')['verification']['logs']
        self.assertEqual(len({baseline, first, second}), 3)
        for path in (baseline, first, second):
            self.assertEqual(Path(path).joinpath('stdout.log').read_text(), 'gate')

    def test_gate_descendant_outliving_leader_still_blocks_recovery(self):
        child = subprocess.Popen(['/bin/sh', '-c', 'sleep 20 &'], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.children.append(child)
        record = {'pid': child.pid, 'pgid': child.pid, 'process_started': sw.process_started(child.pid), 'state': 'running'}
        self.groups.append(record); child.wait(timeout=3)
        self.assertIn(sw.action_process_state(record), ('active', 'unknown'))
        meta = sw.load_meta(self.d); logs = sw.attempt_dir(self.d, meta, 'verify')
        pending = {'kind': 'verify', 'id': logs.name, 'pid': 99999999, 'process_started': 'gone', 'round': 1,
                   'logs': str(logs), 'cmd': 'true', 'expect': []}
        sw.write_atomic(logs / 'operation.json', sw.canonical(pending)); sw.write_atomic(logs / 'process.json', sw.canonical(record))
        meta.update(verification_pending=pending, verification_pid=99999999); sw.save_meta(self.d, meta)
        result = self.cli('recover', 'quality', '--apply', '--ack-uncertain', code=3)
        self.assertIn(result['actions'][0]['state'], ('orphan_active', 'unknown'))

    def test_queue_unknown_gate_holds_capacity_until_explicit_gate_only_recheck(self):
        command = 'touch queue.ready; while [ ! -f queue.release ]; do sleep .05; done'
        self.cli('queue', 'add', 'counter', '--job', 'queued', '--cwd', str(self.cwd), '--verify', command, '--max-attempts', '2')
        self.cli('queue', 'add', 'counter', '--job', 'successor', '--cwd', str(self.cwd), '--verify', 'true', '--depends-on', 'queued')
        self.cli('queue', 'tick')
        self.wait(lambda: (self.cwd / 'queue.ready').exists())
        job = self.h / 'jobs' / 'queued'; meta = sw.load_meta(job)
        logs = Path(meta['verification_pending']['logs']); self.groups.append(sw.load_json(logs / 'process.json'))
        os.kill(meta['verification_pid'], signal.SIGKILL)
        self.wait(lambda: not sw.service_alive(meta['verification_pid']))
        self.assertEqual(self.cli('queue', 'tick')['started'], [])
        self.cli('recover', 'queued', '--apply', '--ack-uncertain', code=3)
        (self.cwd / 'queue.release').touch()
        self.wait(lambda: sw.action_process_state(sw.load_json(logs / 'process.json')) == 'gone')
        self.cli('recover', 'queued', '--apply', '--ack-uncertain')
        self.assertEqual(self.cli('queue', 'tick')['started'], [])
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.cli('verify', 'queued', '--cmd', 'true')
        self.assertEqual(len(sw.load_meta(job)['rounds']), 1)
        result = self.cli('queue', 'tick'); self.assertEqual(len(result['started']), 1)
        self.wait(lambda: sw.load_meta(self.h / 'jobs' / 'successor')['state'] == 'verified')
        successor = self.h / 'jobs' / 'successor'
        self.wait(lambda: not sw.job_alive(sw.load_meta(successor).get('watcher_pid')))
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '3')

    def test_patrol_counts_active_and_interrupted_completion_work(self):
        logs = self.crash_after_receipt()
        rows = sw.patrol_tick(self.h, 600)
        self.assertTrue(any(row.get('phase') == 'completion' for row in rows))
        self.assertIsNone(self.pending('verify'))
        self.cli('verify', 'quality', '--check')
        self.assertTrue((logs / 'recovery.json').exists())


if __name__ == '__main__': unittest.main()
