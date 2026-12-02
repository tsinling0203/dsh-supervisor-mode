#!/usr/bin/env python3
"""Temporary-root overview ownership tests; never contact a model or user DSH."""
from __future__ import annotations
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

CLI = Path(__file__).resolve().parent.parent / 'bin' / 'sw'
sw = types.ModuleType('sw_service_test')
sw.__file__ = str(CLI)
exec(compile(CLI.read_text(), str(CLI), 'exec'), sw.__dict__)


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Service(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h = Path(self.tmp.name).resolve()
        self.env = {**os.environ, 'SW_HOME': str(self.h)}
        self.addCleanup(self.stop)

    def cli(self, *args, ok=True, env=None):
        result = subprocess.run([sys.executable, str(CLI), *args], env=env or self.env,
                                capture_output=True, text=True, timeout=12)
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def stop(self):
        path = self.h / 'serve.json'
        if path.exists():
            value = json.loads(path.read_text())
            if value.get('pid') and value.get('process_started') == sw.process_started(value['pid']):
                try:
                    os.kill(value['pid'], signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def start(self):
        return self.cli('serve', '--port', str(free_port()), '--no-keepalive')

    def test_ready_reuse_health_and_verified_stop(self):
        first = self.start()
        value = sw.service_health(first['port'])
        self.assertEqual(value['home'], str(self.h))
        self.assertEqual(value['cli_sha256'], sw.RUNTIME_SHA256)
        again = self.cli('serve', '--port', str(first['port']), '--no-keepalive')
        self.assertTrue(again['reused'])
        self.assertEqual(again['instance'], first['instance'])
        self.assertFalse((self.h / 'agent.pid').exists())
        self.assertFalse((self.h / 'patrol.pid').exists())
        self.assertTrue(self.cli('serve', '--stop', '--instance', first['instance'])['stopped'])
        self.assertIsNone(sw.service_health(first['port']))

    def test_wrong_instance_refuses_and_preserves_owner(self):
        first = self.start()
        self.cli('serve', '--stop', '--instance', '0' * 32, ok=False)
        self.assertEqual(sw.service_health(first['port'])['instance'], first['instance'])

    def test_other_port_same_root_refuses_without_misreporting_url(self):
        first = self.start()
        self.cli('serve', '--port', str(free_port()), '--no-keepalive', ok=False)
        self.assertEqual(sw.service_health(first['port'])['instance'], first['instance'])

    def test_wrong_root_or_keepalive_cannot_borrow(self):
        first = self.start()
        self.cli('serve', '--port', str(first['port']), ok=False)
        other = {**self.env, 'SW_HOME': str(self.h / 'other')}
        self.cli('serve', '--port', str(first['port']), '--no-keepalive', env=other, ok=False)
        self.assertEqual(sw.service_health(first['port'])['instance'], first['instance'])

    def test_legacy_pid_and_reused_pid_never_receive_signal(self):
        (self.h / 'serve.pid').write_text(str(os.getpid()))
        self.cli('serve', '--stop', ok=False)
        record = {'v': 1, 'instance': '1' * 32, 'pid': os.getpid(), 'process_started': 'different start',
                  'home': str(self.h), 'port': free_port(), 'cli_sha256': '0' * 64, 'keepalive': False}
        (self.h / 'serve.json').write_text(json.dumps(record))
        self.cli('serve', '--stop', ok=False)

    def test_unknown_live_process_identity_blocks_replacement(self):
        record = {'v': 1, 'instance': '1' * 32, 'pid': os.getpid(), 'process_started': 'known start',
                  'home': str(self.h), 'port': free_port(), 'cli_sha256': '0' * 64, 'keepalive': False}
        (self.h / 'serve.json').write_text(json.dumps(record))
        args = types.SimpleNamespace(home=str(self.h), port=record['port'], instance=None, no_keepalive=True)
        with patch.object(sw, 'process_started', return_value=None):
            with self.assertRaises(SystemExit):
                sw.cmd__serve(args)
        with patch.object(sw.os, 'kill', side_effect=PermissionError):
            self.assertTrue(sw.service_alive(record['pid']))

    def test_damaged_record_types_are_rejected(self):
        record = {'v': True, 'instance': '1' * 32, 'pid': os.getpid(), 'process_started': None,
                  'home': str(self.h), 'port': 1234, 'cli_sha256': '0' * 64, 'keepalive': False}
        (self.h / 'serve.json').write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            sw.service_record(self.h)

    def test_dsh_home_selects_same_default_root_without_sw_home(self):
        env = {**os.environ, 'DSH_HOME': str(self.h / 'dsh')}
        env.pop('SW_HOME', None)
        self.cli('config', 'show', env=env)
        self.assertTrue((self.h / 'dsh' / 'workers' / 'jobs').is_dir())


if __name__ == '__main__':
    unittest.main()
