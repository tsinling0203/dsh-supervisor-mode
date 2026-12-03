#!/usr/bin/env python3
"""Closed raw stream archives preserve receipts and refuse live/unknown writers."""
from __future__ import annotations
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('quality_fixture', Path(__file__).with_name('test-quality.py'))
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
sw, CLI = fixture.sw, fixture.CLI


class ExecutionLogs(unittest.TestCase):
    setUp = fixture.Quality.setUp
    cli = fixture.Quality.cli
    start = fixture.Quality.start
    wait = fixture.Quality.wait
    cleanup_processes = fixture.Quality.cleanup_processes

    def archive(self, path, apply=True, code=0):
        return self.cli('logs', 'compact', '--file', str(path.relative_to(self.h)), *(['--apply'] if apply else []), code=code)

    def test_worker_archive_preserves_observed_receipts_tail_and_metadata(self):
        path = self.d / 'r1/events.jsonl'; before = sw.log_receipt(path); stamp = path.stat().st_mtime_ns
        meta = (self.d / 'meta.json').read_bytes()
        result = self.archive(path)
        self.assertEqual(result['kind'], 'execution'); self.assertGreater(result['segments'], 0)
        self.assertEqual(path.stat().st_size, 0); self.assertEqual(path.stat().st_mtime_ns, stamp)
        self.assertEqual(sw.log_receipt(path), before)
        self.assertEqual(sw.worker_event_summary(path, 'dsh')['text'], 'DONE')
        self.assertEqual(sw.process_evidence(self.d, sw.load_meta(self.d), 1)['exit'], 0)
        self.assertIn('DONE', self.cli_text('log', 'quality'))
        self.assertEqual((self.d / 'meta.json').read_bytes(), meta)
        self.assertEqual(self.cli('verify', 'quality', '--check')['verdict'], 'pass')

    def cli_text(self, *args):
        result = subprocess.run([sys.executable, str(CLI), *args], env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_gate_and_review_raw_streams_archive_without_reexecution(self):
        self.cli('verify', 'quality', '--cmd', "printf 'gate output\\n'")
        gate = Path(sw.load_meta(self.d)['verdict']['logs']) / 'stdout.log'; original = sw.log_receipt(gate)
        self.archive(gate); self.assertEqual(sw.log_receipt(gate), original)
        self.cli('review', 'quality')
        review = Path(sw.load_meta(self.d)['review']['logs']) / 'events.jsonl'; original = sw.log_receipt(review)
        self.archive(review); self.assertEqual(sw.log_receipt(review), original)
        self.assertEqual((self.root / 'reviews').read_text(), '1')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '1')
        self.assertEqual(self.cli('result', 'get', 'quality')['review']['verdict'], 'pass')

    def test_continue_uses_new_raw_files_and_keeps_archived_round(self):
        path = self.d / 'r1/events.jsonl'; original = sw.log_receipt(path); self.archive(path)
        self.cli('continue', 'quality', 'counter')
        self.wait(lambda: len(sw.load_meta(self.d).get('rounds', [])) == 2 and sw.load_meta(self.d).get('state') == 'verified')
        self.assertEqual((self.cwd / 'runs.txt').read_text(), '2')
        self.assertEqual(sw.log_receipt(path), original)
        self.assertGreater((self.d / 'r2/events.jsonl').stat().st_size, 0)
        self.assertEqual(self.cli('result', 'get', 'quality', '--round', '1')['execution']['exit'], 0)

    def test_archive_rejects_supervisor_identity_active_or_unknown(self):
        path = self.d / 'r1/events.jsonl'; launch_path = path.parent / 'launch.json'
        record = sw.load_json(launch_path); original = path.read_bytes()
        for stamp in (sw.process_started(os.getpid()), None):
            sw.write_atomic(launch_path, sw.canonical({**record, 'supervisor_pid': os.getpid(), 'supervisor_started': stamp}))
            self.archive(path, code=2)
            self.assertEqual(path.read_bytes(), original)

    def test_archive_rejects_starting_or_mismatched_native_process(self):
        path = self.d / 'r1/events.jsonl'; engine = path.parent / 'engine.json'; original = sw.load_json(engine)
        for update in ({'state': 'starting'}, {'id': 'different'}):
            sw.write_atomic(engine, sw.canonical({**original, **update}))
            self.archive(path, code=2)
        self.assertFalse(sw.log_paths(path)[1].exists())

    def test_escaped_writer_handle_protects_log_after_recorded_group_ended(self):
        path = self.d / 'r1/stderr.log'; path.write_text('raw evidence')
        ready = self.root / 'writer.ready'
        script = 'import sys,time;from pathlib import Path;f=Path(sys.argv[1]).open("ab");Path(sys.argv[2]).touch();time.sleep(30)'
        writer = subprocess.Popen([sys.executable, '-c', script, str(path), str(ready)], start_new_session=True)
        self.children.append(writer); self.wait(ready.exists)
        self.assertIn(writer.pid, sw.log_write_handles(path))
        self.archive(path, code=2); self.assertEqual(path.read_text(), 'raw evidence')
        writer.terminate(); writer.wait(timeout=5)
        self.archive(path); self.assertEqual(sw.log_receipt(path)['bytes'], len('raw evidence'))

    def test_unknown_fd_inspection_fails_without_truncation(self):
        path = self.d / 'r1/events.jsonl'; original = path.read_bytes()
        with patch.object(sw, 'log_write_handles', side_effect=ValueError('unconfirmed writer')):
            with self.assertRaisesRegex(ValueError, 'unconfirmed'):
                with sw.execution_archive_guard(self.h, path): pass
        self.assertEqual(path.read_bytes(), original)

    def test_lsof_missing_descriptor_access_is_unconfirmed(self):
        path = self.d / 'r1/events.jsonl'
        probe = subprocess.CompletedProcess([], 0, 'p123\nfmem\n', '')
        with patch.object(sw.sys, 'platform', 'darwin'), patch.object(sw.shutil, 'which', return_value='/usr/sbin/lsof'), patch.object(sw.subprocess, 'run', return_value=probe):
            with self.assertRaisesRegex(ValueError, 'descriptor access'): sw.log_write_handles(path)

    def test_live_review_cannot_archive_until_exit(self):
        (self.cwd / 'review.delay').touch()
        parent = self.start('review', 'quality')
        self.wait(lambda: (self.root / 'review.ready').exists())
        logs = Path(sw.load_meta(self.d)['review_pending']['logs'])
        path = logs / 'events.jsonl'; original = path.read_bytes()
        self.archive(path, code=2)
        self.assertEqual(path.read_bytes(), original)
        (self.root / 'review.release').touch()
        self.assertEqual(parent.wait(timeout=10), 0)
        self.archive(path)
        self.assertIn('VERDICT: PASS', sw.worker_event_summary(path, 'dsh')['text'])

    def test_live_descendant_group_blocks_even_if_leader_is_gone(self):
        path = self.d / 'r1/events.jsonl'
        with patch.object(sw, 'action_process_state', return_value='active'):
            with self.assertRaisesRegex(ValueError, 'process/group'):
                with sw.execution_archive_guard(self.h, path): pass
        self.assertFalse(sw.log_paths(path)[1].exists())

    def test_corrupt_archived_events_cannot_validate_original_worker(self):
        path = self.d / 'r1/events.jsonl'; self.archive(path)
        layout = sw.log_layout(path); (sw.log_paths(path)[0] / layout['segments'][0]['file']).write_bytes(b'corrupt')
        observation = sw.worker_observation(self.d, sw.load_meta(self.d), 1)
        self.assertIsNone(observation['summary'])
        self.assertTrue(observation['execution']['log_error'])
        self.assertEqual(observation['execution']['exit'], 0)
        self.assertEqual(observation['execution']['outcome'], 'unknown')

    def test_existing_capture_output_is_not_overwritten(self):
        logs = self.root / 'capture'; logs.mkdir(); (logs / 'events.jsonl').write_text('retained')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            sw.run_agent_capture('dsh', str(self.cwd), 'task', h=self.h, log_dir=logs)
        self.assertEqual((logs / 'events.jsonl').read_text(), 'retained')
        self.assertFalse((logs / 'execution.json').exists())

    def test_invalid_pending_timestamp_does_not_truncate_raw(self):
        path = self.d / 'r1/events.jsonl'; original = path.read_bytes()
        with patch.object(sw, 'log_layout', side_effect=RuntimeError('crash before truncate')):
            with self.assertRaises(RuntimeError): sw.compact_log(path, {'v': 1, 'first': 0, 'base': 0, 'segments': []})
        index = sw.log_paths(path)[1]; layout = sw.load_json(index); layout['pending']['raw_mtime_ns'] = 'invalid'
        sw.write_atomic(index, sw.canonical(layout))
        with self.assertRaisesRegex(ValueError, 'timestamp'): sw.log_receipt(path)
        self.assertEqual(path.read_bytes(), original)

    def test_bounded_incremental_events_and_oversized_line_refusal(self):
        path = self.root / 'events'
        path.write_bytes(b'x' * 200000)
        offset, pending, objects = sw._read_new_events(path, 0, b'')
        self.assertEqual(offset, 65536); self.assertEqual(len(pending), 65536); self.assertEqual(objects, [])
        with self.assertRaisesRegex(ValueError, '1 MiB'): sw._read_new_events(path, 0, b'x' * 1048576)

    def test_worker_exit_drains_all_bounded_event_batches(self):
        fake = self.bin / 'dsh'
        with fake.open('a') as stream:
            stream.write("\nfor i in range(4000): print(json.dumps({'type':'text','text':'padding' * 25}))\nprint(json.dumps({'type':'tool_result','status':'ok','result':'LATE-MIRROR'}))\nprint(json.dumps({'type':'final','text':'DONE'}))\n")
        output = self.cli_text('run', 'counter', '--cwd', str(self.cwd), '--job', 'large', '--verify', 'true')
        self.assertIn('LATE-MIRROR', output)
        self.assertIn('LATE-MIRROR', (self.h / 'jobs/large/r1/mirror.log').read_text())

    def test_follow_keeps_bytes_appended_after_initial_tail(self):
        path = self.d / 'r1/events.jsonl'
        original = sw.log_tail_page
        def tail(*args, **kwargs):
            result = original(*args, **kwargs)
            with path.open('ab') as stream: stream.write(b'{"type":"final","text":"APPENDED"}\n')
            return result
        output = io.StringIO()
        with patch.object(sw, 'log_tail_page', side_effect=tail), contextlib.redirect_stdout(output):
            sw.main(['--home', str(self.h), 'log', 'quality', '--follow', '--timeout', '1'])
        self.assertIn('APPENDED', output.getvalue())


if __name__ == '__main__': unittest.main()
