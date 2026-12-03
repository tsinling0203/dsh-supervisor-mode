#!/usr/bin/env python3
"""Diagnostic archives: exact bytes, stable cursors and crash/concurrency safety."""
from __future__ import annotations
import contextlib
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

CLI = Path(__file__).resolve().parent.parent / 'bin/sw'
sw = types.ModuleType('sw_logs'); sw.__file__ = str(CLI)
exec(compile(CLI.read_text(), str(CLI), 'exec'), sw.__dict__)


class Logs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.h = Path(self.temp.name)
        (self.h / 'jobs/j').mkdir(parents=True)
        self.path = self.h / 'jobs/j/progress.jsonl'
        self.data = b''.join((json.dumps({'ts': str(n), 'idle_s': n, 'last': 'x' * 200}) + '\n').encode() for n in range(1200))
        self.path.write_bytes(self.data)

    def compact(self):
        with sw.file_lock(sw.log_paths(self.path)[2]):
            return sw.compact_log(self.path)

    def contents(self):
        with sw.open_log(self.path) as stream: return stream.read()

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), '--home', str(self.h)] + list(args), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result

    def test_archive_preserves_exact_bytes_and_append(self):
        layout = self.compact()
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(layout['base'], len(self.data))
        sw.append_jsonl(self.path, {'last': 'new'})
        self.assertEqual(self.contents(), self.data + b'{"last": "new"}\n')
        self.assertEqual(sw.daemon_recent(self.path, 1), [{'last': 'new'}])

    def test_multiple_segments_random_seek_and_repeated_compact(self):
        with patch.object(sw, 'LOG_PART_BYTES', 1024):
            self.compact()
            sw.append_jsonl(self.path, {'n': 1}); self.compact()
            with sw.open_log(self.path) as stream:
                for offset in (0, 997, 1024, 65535, len(self.data) - 3):
                    stream.seek(offset)
                    self.assertEqual(stream.read(3000), (self.data + b'{"n": 1}\n')[offset:offset + 3000])
                stream.seek(-9, os.SEEK_END)
                self.assertEqual(stream.read(), b'{"n": 1}\n')

    def test_cursor_survives_rotation(self):
        before = json.loads(self.cli('logs', 'read', '--file', 'jobs/j/progress.jsonl', '--limit', '37').stdout)
        self.compact()
        after = json.loads(self.cli('logs', 'read', '--file', 'jobs/j/progress.jsonl', '--cursor', str(before['cursor']), '--limit', '41').stdout)
        self.assertEqual(after['text'].encode(), self.data[37:78])
        self.assertEqual(after['cursor'], 78)

    def test_rotation_does_not_drop_older_progress(self):
        with patch.object(sw, 'LOG_ROLL_BYTES', 1): sw.append_jsonl(self.path, {'ts': 'new', 'idle_s': 0})
        self.assertEqual(len(sw.read_jsonl(self.path)), 1201)
        result = self.cli('progress', 'j', '-n', '2').stdout
        self.assertIn('1199', result); self.assertIn('new', result)

    def test_tail_is_bounded_and_handles_exact_line_boundary(self):
        self.path.write_bytes(b'a\nb\nc\n')
        self.assertEqual(sw.log_tail(self.path, 10, 4), ['b', 'c'])
        self.assertEqual(sw.log_tail(self.path, 10, 3), ['c'])
        self.path.write_bytes(b'x' * 200000 + b'\nlast\n')
        self.assertEqual(sw.log_tail(self.path), ['last'])

    def test_preview_leaves_raw_unchanged(self):
        result = json.loads(self.cli('logs', 'compact', '--file', 'jobs/j/progress.jsonl').stdout)
        self.assertFalse(result['applied']); self.assertEqual(self.path.read_bytes(), self.data)
        self.assertFalse(sw.log_paths(self.path)[1].exists())

    def test_crash_before_index_commit_ignores_staging(self):
        original = sw.write_atomic
        def fail(path, text):
            if 'pending' in json.loads(text): raise OSError('crash before commit')
            original(path, text)
        with patch.object(sw, 'write_atomic', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'crash'): self.compact()
        self.assertEqual(self.contents(), self.data)
        self.assertTrue(list(sw.log_paths(self.path)[0].iterdir()))
        layout = self.compact()
        self.assertEqual(self.contents(), self.data)
        self.assertEqual(len(list(sw.log_paths(self.path)[0].iterdir())), len(layout['segments']))

    def test_crash_after_index_before_truncate_recovers_once(self):
        original = sw.log_layout
        with patch.object(sw, 'log_layout', side_effect=RuntimeError('crash')):
            with sw.file_lock(sw.log_paths(self.path)[2]):
                with self.assertRaises(RuntimeError): sw.compact_log(self.path, {'v': 1, 'first': 0, 'base': 0, 'segments': []})
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(self.contents(), self.data)
        self.assertEqual(self.contents(), self.data)
        self.assertNotIn('pending', original(self.path))

    def test_crash_after_truncate_before_final_commit(self):
        original = sw.write_atomic
        committed = []
        def fail(path, text):
            layout = json.loads(text)
            if 'pending' in layout: committed.append(True)
            elif committed: raise OSError('crash after truncate')
            original(path, text)
        with patch.object(sw, 'write_atomic', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'crash'): self.compact()
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(self.contents(), self.data)

    def pending(self):
        with patch.object(sw, 'log_layout', side_effect=RuntimeError('crash')):
            with self.assertRaises(RuntimeError):
                sw.compact_log(self.path, {'v': 1, 'first': 0, 'base': 0, 'segments': []})
        return json.loads(sw.log_paths(self.path)[1].read_text())

    def test_pending_corrupt_segment_never_truncates_original(self):
        layout = self.pending()
        (sw.log_paths(self.path)[0] / layout['segments'][0]['file']).write_bytes(b'bad gzip')
        with self.assertRaises((OSError, ValueError)): self.contents()
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_pending_raw_change_refuses_data_loss(self):
        self.pending(); self.path.write_bytes(self.data + b'late writer\n')
        with self.assertRaisesRegex(ValueError, 'changed'): self.contents()
        self.assertEqual(self.path.read_bytes(), self.data + b'late writer\n')

    def test_corrupt_committed_segment_rejected(self):
        layout = self.compact()
        path = sw.log_paths(self.path)[0] / layout['segments'][0]['file']
        with gzip.open(path, 'wb') as stream: stream.write(b'wrong content')
        with self.assertRaisesRegex(ValueError, 'integrity'): self.contents()

    def test_unindexed_orphan_fails_closed(self):
        parts = sw.log_paths(self.path)[0]; parts.mkdir()
        (parts / ('0' * 32 + '.gz')).write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'no committed index'): self.contents()
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_concurrent_writers_and_archive_keep_all_records(self):
        self.path.write_bytes(b'')
        def writer(n):
            for i in range(40): sw.append_jsonl(self.path, {'n': n, 'i': i})
        with patch.object(sw, 'LOG_ROLL_BYTES', 500), patch.object(sw, 'LOG_PART_BYTES', 1024):
            with ThreadPoolExecutor(max_workers=5) as pool:
                futures = [pool.submit(writer, n) for n in range(4)]
                futures.append(pool.submit(lambda: [self.compact() for _ in range(15)]))
                for future in futures: future.result()
            rows = sw.read_jsonl(self.path)
        self.assertEqual(len(rows), 160)
        self.assertEqual({(r['n'], r['i']) for r in rows}, {(n, i) for n in range(4) for i in range(40)})

    def test_real_process_writers(self):
        self.path.write_bytes(b'')
        code = "import sys,types; from pathlib import Path; m=types.ModuleType('s');m.__file__=sys.argv[1];exec(compile(Path(sys.argv[1]).read_text(),sys.argv[1],'exec'),m.__dict__);m.LOG_ROLL_BYTES=500;[m.append_jsonl(Path(sys.argv[2]),{'pid':sys.argv[3],'i':i}) for i in range(30)]"
        children = [subprocess.Popen([sys.executable, '-c', code, str(CLI), str(self.path), str(n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(3)]
        try:
            for child in children:
                out, err = child.communicate(timeout=15)
                self.assertEqual(child.returncode, 0, err)
        finally:
            for child in children:
                if child.poll() is None: child.kill(); child.communicate()
        self.assertEqual(len(sw.read_jsonl(self.path)), 90)

    def test_proof_logs_and_path_escape_refused(self):
        for value in ('jobs/j/r1/events.jsonl', 'registry.jsonl', '../pipeline.jsonl', str(self.path), 'jobs/../progress.jsonl'):
            self.cli('logs', 'compact', '--file', value, '--apply', ok=False)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_symlink_refused(self):
        alias = self.h / 'jobs/alias'; alias.symlink_to(self.h / 'jobs/j', target_is_directory=True)
        self.cli('logs', 'compact', '--file', 'jobs/alias/progress.jsonl', '--apply', ok=False)
        index = sw.log_paths(self.path)[1]; index.symlink_to(self.path)
        self.cli('logs', 'read', '--file', 'jobs/j/progress.jsonl', ok=False)

    def test_invalid_limits_and_output_collision(self):
        self.cli('logs', 'read', '--file', 'jobs/j/progress.jsonl', '--limit', '65537', ok=False)
        self.cli('logs', 'read', '--file', 'jobs/j/progress.jsonl', '--cursor', '-1', ok=False)
        self.cli('progress', 'j', '-n', '0', ok=False)
        self.cli('logs', 'compact', '--file', 'jobs/j/progress.jsonl', '--apply', '--out', str(self.path), ok=False)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_background_maintenance_receipt(self):
        result = json.loads(self.cli('logs', 'compact', '--file', 'jobs/j/progress.jsonl', '--apply', '--bg').stdout)
        output = Path(result['file'])
        until = time.monotonic() + 10
        while not output.exists() and time.monotonic() < until: time.sleep(.03)
        self.assertEqual(json.loads(output.read_text())['state'], 'ok')
        self.assertEqual(self.contents(), self.data)

    def test_background_integrity_error_has_receipt(self):
        parts = sw.log_paths(self.path)[0]; parts.mkdir()
        (parts / ('0' * 32 + '.gz')).write_bytes(b'corrupt')
        result = json.loads(self.cli('logs', 'compact', '--file', 'jobs/j/progress.jsonl', '--apply', '--bg').stdout)
        output = Path(result['file']); until = time.monotonic() + 10
        while not output.exists() and time.monotonic() < until: time.sleep(.03)
        self.assertEqual(json.loads(output.read_text())['state'], 'error')
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_log_sidecars_excluded_from_workspace_snapshots(self):
        root = self.h / 'pipeline.jsonl'; root.write_bytes(b'log')
        with sw.file_lock(sw.log_paths(root)[2]): sw.compact_log(root)
        for path in self.h.rglob('*'):
            self.assertTrue(sw.is_worker_state(path, self.h, self.h), str(path))


if __name__ == '__main__': unittest.main()
