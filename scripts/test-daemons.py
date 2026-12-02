#!/usr/bin/env python3
"""Independent daemon ownership with real temporary processes; no model calls."""
from __future__ import annotations
import json
import os
import signal
import socket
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
sw = types.ModuleType('sw_daemon_tests')
sw.__file__ = str(CLI)
exec(compile(CLI.read_text(), str(CLI), 'exec'), sw.__dict__)


class Daemons(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h = Path(self.tmp.name).resolve()
        (self.h / 'jobs').mkdir()
        (self.h / 'notices').mkdir()
        self.env = {**os.environ, 'SW_HOME': str(self.h)}
        self.owned = set()
        self.addCleanup(self.cleanup_daemons)

    def cleanup_daemons(self):
        for name in ('agent', 'patrol'):
            path = self.h / (name + '.daemon.json')
            if path.exists():
                record = json.loads(path.read_text())
                if record['pid'] in self.owned and sw.process_started(record['pid']) == record['process_started']:
                    subprocess.run([sys.executable, str(CLI), name, 'stop'], env=self.env,
                                   capture_output=True, timeout=10)
        for pid in self.owned:
            if sw.service_alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        self.wait_for(lambda: all(not sw.service_alive(pid) for pid in self.owned))

    def cli(self, *args, code=0, source=CLI):
        result = subprocess.run([sys.executable, str(source), *args], env=self.env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout) if code == 0 else result

    def start(self, name, *args, source=CLI):
        result = self.cli(name, 'start', *args, source=source)
        self.owned.add(result['pid'])
        return result

    def wait_for(self, condition, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail('condition did not become true')

    def sleeper(self):
        process = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(120)'])
        def cleanup():
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=3)
        self.addCleanup(cleanup)
        return process

    def fake_record(self, name, pid, started):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        record = {'v': 1, 'name': name, 'instance': '1' * 32, 'pid': pid, 'process_started': started,
                  'home': str(self.h), 'cli_sha256': sw.RUNTIME_SHA256, 'port': port,
                  'options': {'interval': 1.0} if name == 'agent' else {'interval': 120, 'stall': 600}}
        (self.h / (name + '.daemon.json')).write_text(json.dumps(record))
        (self.h / (name + '.pid')).write_text(str(pid))
        return record

    def test_ready_reuse_and_stop_both_daemons_preserve_unrelated_process(self):
        unrelated = self.sleeper()
        for name in ('agent', 'patrol'):
            with self.subTest(name=name):
                first = self.start(name)
                status = self.cli(name, 'status')
                self.assertEqual(status[name], 'running')
                self.assertTrue(status['version_current'])
                self.assertEqual(sw.daemon_health(status['record'])['instance'], first['instance'])
                self.assertEqual(self.start(name)['instance'], first['instance'])
                self.assertTrue(self.cli(name, 'stop', '--instance', first['instance'])['stopped'])
                self.assertEqual(self.cli(name, 'status')[name], 'stopped')
                self.assertIsNone(unrelated.poll())

    def test_simultaneous_starts_publish_one_owner(self):
        for name in ('agent', 'patrol'):
            with self.subTest(name=name), ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(lambda _: self.start(name), range(5)))
                self.assertEqual(len({value['instance'] for value in results}), 1)
                self.assertEqual(sum(value['spawned'] for value in results), 1)

    def test_wrong_instance_refuses_stop_and_restart(self):
        for name in ('agent', 'patrol'):
            first = self.start(name)
            for action in ('stop', 'restart'):
                self.cli(name, action, '--instance', '0' * 32, code=2)
                self.assertEqual(self.cli(name, 'status')['instance'], first['instance'])

    def test_old_version_requires_explicit_restart(self):
        old = self.h / 'old-sw'
        old.write_text(CLI.read_text() + '\n# previous installation\n')
        for name in ('agent', 'patrol'):
            first = self.start(name, source=old)
            self.assertFalse(self.cli(name, 'status')['version_current'])
            self.cli(name, 'start', code=2)
            self.assertTrue(sw.service_alive(first['pid']))
            replacement = self.cli(name, 'restart', '--instance', first['instance'])
            self.owned.add(replacement['pid'])
            self.assertNotEqual(replacement['instance'], first['instance'])
            self.assertTrue(self.cli(name, 'status')['version_current'])
            self.assertFalse(sw.service_alive(first['pid']))

    def test_legacy_pid_and_negative_pid_are_never_signaled_or_replaced(self):
        unrelated = self.sleeper()
        for name in ('agent', 'patrol'):
            path = self.h / (name + '.pid')
            for pid in (unrelated.pid, -1):
                path.write_text(str(pid))
                self.assertEqual(self.cli(name, 'status')[name], 'unknown')
                for action in ('start', 'stop', 'restart'):
                    self.cli(name, action, code=2)
                self.assertEqual(path.read_text(), str(pid))
                self.assertIsNone(unrelated.poll())
            path.unlink()

    def test_reused_pid_stop_refuses_but_start_can_retire_stale_record(self):
        unrelated = self.sleeper()
        for name in ('agent', 'patrol'):
            self.fake_record(name, unrelated.pid, 'another process start')
            self.assertEqual(self.cli(name, 'status')[name], 'stale')
            self.cli(name, 'stop', code=2)
            started = self.start(name)
            self.assertNotEqual(started['pid'], unrelated.pid)
            self.assertIsNone(unrelated.poll())

    def test_live_record_without_owner_lease_cannot_be_signaled(self):
        unrelated = self.sleeper()
        self.fake_record('agent', unrelated.pid, sw.process_started(unrelated.pid))
        self.assertEqual(self.cli('agent', 'status')['agent'], 'unknown')
        self.cli('agent', 'stop', code=2)
        self.cli('agent', 'start', code=2)
        self.assertIsNone(unrelated.poll())

    def test_unreachable_health_is_uncertain_not_dead(self):
        started = self.start('agent')
        path = self.h / 'agent.daemon.json'
        original = path.read_text()
        record = json.loads(original)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); record['port'] = sock.getsockname()[1]
        path.write_text(json.dumps(record))
        try:
            self.assertEqual(self.cli('agent', 'status')['agent'], 'unknown')
            self.cli('agent', 'stop', code=2)
            self.cli('agent', 'start', code=2)
            self.assertTrue(sw.service_alive(started['pid']))
        finally:
            path.write_text(original)

    def test_agent_offset_initialization_precedes_readiness_and_survives_restart(self):
        history = self.h / 'registry.jsonl'
        history.write_text('{"kind":"noop"}\n')
        first = self.start('agent', '--interval', '0.05')
        initial = int((self.h / 'agent.offset').read_text())
        self.assertEqual(initial, history.stat().st_size)
        with history.open('a') as stream:
            stream.write('{"kind":"noop"}\n')
        self.wait_for(lambda: int((self.h / 'agent.offset').read_text()) == history.stat().st_size)
        previous = (self.h / 'agent.offset').read_text()
        result = self.cli('agent', 'restart', '--instance', first['instance'], '--interval', '0.05')
        self.owned.add(result['pid'])
        self.assertEqual((self.h / 'agent.offset').read_text(), previous)

    def test_explicit_interval_reconfiguration_replaces_only_verified_daemon(self):
        first = self.start('agent', '--interval', '0.1')
        with patch.dict(os.environ, self.env):
            self.assertFalse(sw.ensure_agent(self.h))
        second = self.start('agent', '--interval', '0.2')
        self.assertNotEqual(second['instance'], first['instance'])
        self.assertEqual(self.cli('agent', 'status')['record']['options']['interval'], 0.2)
        self.start('patrol', '--interval', '30', '--stall', '90')
        self.assertEqual(self.cli('patrol', 'status')['record']['options'], {'interval': 30, 'stall': 90})

    def test_restart_without_flags_retains_agent_interval(self):
        first = self.start('agent', '--interval', '0.2')
        replacement = self.cli('agent', 'restart', '--instance', first['instance'])
        self.owned.add(replacement['pid'])
        self.assertEqual(replacement['interval'], 0.2)
        self.assertEqual(self.cli('agent', 'status')['record']['options']['interval'], 0.2)

    def test_invalid_patrol_batch_cannot_partially_change_configuration(self):
        original = {'patrol': {'interval': 120, 'stall': 600}, 'worker': {'agent': 'dsh'}}
        path = self.h / 'config.json'; path.write_text(json.dumps(original))
        self.cli('patrol', 'start', '--interval', '30', '--stall', '0', code=2)
        self.assertEqual(json.loads(path.read_text()), original)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda n: sw.save_patrol_defaults(self.h, 30 + n, 90 + n), range(4)))
        config = json.loads(path.read_text())
        self.assertEqual(config['patrol']['stall'] - config['patrol']['interval'], 60)
        self.assertEqual(config['worker'], original['worker'])

    def test_wrong_patrol_instance_cannot_change_configuration_before_refusal(self):
        self.start('patrol', '--interval', '120', '--stall', '600')
        before = (self.h / 'config.json').read_bytes()
        self.cli('patrol', 'restart', '--instance', '0' * 32, '--interval', '30', code=2)
        self.assertEqual((self.h / 'config.json').read_bytes(), before)

    def test_invalid_intervals_and_damaged_configuration_fail_without_overwrite(self):
        for value in ('nan', 'inf', '0', '-1'):
            self.cli('agent', 'start', '--interval', value, code=2)
        path = self.h / 'config.json'
        path.write_text('{broken')
        self.cli('config', 'set', 'worker.agent', 'dsh', code=2)
        self.cli('patrol', 'start', '--interval', '30', code=2)
        self.assertEqual(path.read_text(), '{broken')

    def test_concurrent_configuration_writes_preserve_distinct_keys(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda n: self.cli('config', 'set', 'test.key' + str(n), str(n)), range(6)))
        data = json.loads((self.h / 'config.json').read_text())
        self.assertEqual(data['test'], {'key' + str(n): n for n in range(6)})

    def test_keepalive_persists_version_errors_without_terminating_old_daemon(self):
        old = self.h / 'old-sw'; old.write_text(CLI.read_text() + '\n# previous version\n')
        first = self.start('agent', source=old)
        with patch.dict(os.environ, self.env):
            sw.keepalive(self.h, throttle=0)
        result = json.loads((self.h / 'serve.keepalive.json').read_text())
        self.assertFalse(result['daemons']['agent']['ok'])
        patrol = json.loads((self.h / 'patrol.daemon.json').read_text())
        self.owned.add(patrol['pid'])
        self.assertTrue(sw.service_alive(first['pid']))

    def test_dispatch_maintenance_failure_does_not_hide_or_repeat_started_worker(self):
        unrelated = self.sleeper()
        (self.h / 'patrol.pid').write_text(str(unrelated.pid))
        fakebin = self.h / 'fakebin'; fakebin.mkdir()
        executable = fakebin / 'dsh'
        executable.write_text('#!' + sys.executable + '\nimport json,sys\nsys.stdin.read()\nprint(json.dumps({"type":"final","text":"DONE"}))\n')
        executable.chmod(0o755)
        self.env['PATH'] = str(fakebin) + os.pathsep + os.environ.get('PATH', '')
        project = self.h / 'project'; project.mkdir()
        result = self.cli('dispatch', 'ok', '--job', 'maintenance-failed', '--agent', 'dsh',
                          '--cwd', str(project), '--verify', 'true')
        self.assertIn('ownership proof', result['patrol_error'])
        path = self.h / 'jobs' / result['job'] / 'meta.json'
        self.wait_for(lambda: json.loads(path.read_text()).get('state') == 'verified')
        self.assertEqual(len(json.loads(path.read_text())['rounds']), 1)
        self.wait_for(lambda: not sw.service_alive(json.loads(path.read_text()).get('launcher_pid')))
        self.assertIsNone(unrelated.poll())

    def test_duplicate_internal_loop_and_crash_recovery_preserve_one_consumer(self):
        first = self.start('agent')
        self.cli('agent', '_loop', '--instance', 'f' * 32, code=2)
        self.assertEqual(self.cli('agent', 'status')['instance'], first['instance'])
        committed = (self.h / 'agent.offset').read_text()
        os.kill(first['pid'], signal.SIGKILL)
        self.wait_for(lambda: not sw.service_alive(first['pid']))
        second = self.start('agent')
        self.assertNotEqual(second['instance'], first['instance'])
        self.assertEqual((self.h / 'agent.offset').read_text(), committed)

    def test_patrol_idle_exit_uses_elapsed_hour_not_tick_count(self):
        script = ('import types;from pathlib import Path;from unittest.mock import patch;'
                  'sw=types.ModuleType("idle_test");sw.__file__=' + repr(str(CLI)) + ';'
                  'exec(compile(Path(sw.__file__).read_text(),sw.__file__,"exec"),sw.__dict__);'
                  'clock=iter([0.0,3601.0]);'
                  'sw.time.monotonic=lambda:next(clock);'
                  'sw.daemon_loop(Path(' + repr(str(self.h)) + '),"patrol",{"interval":120,"stall":600})')
        result = subprocess.run([sys.executable, '-c', script], env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.h / 'patrol.jsonl').read_text().splitlines()[-1])['event'], 'exit_idle')
        self.assertFalse((self.h / 'patrol.daemon.json').exists())


if __name__ == '__main__':
    unittest.main()
