#!/usr/bin/env python3
"""离线回归：真实 CLI + 本地假 dsh，不调用模型、不启动常驻守护进程。"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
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

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "sw"
sw = types.ModuleType("sw_reliability")
sw.__file__ = str(CLI)
exec(compile(CLI.read_text("utf-8"), str(CLI), "exec"), sw.__dict__)

FAKE_DSH = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
task = sys.stdin.read().strip()
print(json.dumps({"type": "session", "sessionId": "offline-session"}), flush=True)
if task == "weaken":
    Path("test_value.py").write_text("def test_value():\n    pass\n")
if task == "long":
    child = subprocess.Popen([sys.executable, "-c",
        "import signal,time;from pathlib import Path;"
        "signal.signal(signal.SIGTERM,signal.SIG_IGN);"
        "Path('child.ready').write_text('ready');time.sleep(120)"])
    Path("child.pid").write_text(str(child.pid))
    time.sleep(120)
print(json.dumps({"type": "final", "text": "DONE"}), flush=True)
'''


class Reliability(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.cwd = self.base / "project"
        self.cwd.mkdir()
        self.h = self.base / "workers"
        (self.h / "jobs").mkdir(parents=True)
        (self.h / "notices").mkdir()
        fakebin = self.base / "bin"
        fakebin.mkdir()
        executable = fakebin / "dsh"
        executable.write_text("#!" + sys.executable + "\n" + FAKE_DSH, "utf-8")
        executable.chmod(0o755)
        self.env = {**os.environ, "SW_HOME": str(self.h),
                    "PATH": str(fakebin) + os.pathsep + os.environ.get("PATH", "")}
        # 只用于单元调用；CLI 的环境显式传入。
        self.addCleanup(patch.stopall)
        patch.object(sw, "CRED_FILE", self.base / "absent-credentials").start()

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, str(CLI), *args], cwd=str(self.cwd),
                           env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p

    def job(self, protect=False):
        d = self.h / "jobs" / "test-job"
        d.mkdir()
        meta = {"job": d.name, "owner": "offline", "cwd": str(self.cwd),
                "state": "settled", "outcome": "ok", "created": sw.now(),
                "rounds": [{"n": 1}], "protect_tests": protect,
                "verify_cmd": "true", "expect": []}
        sw.save_meta(d, meta)
        return d, meta

    def run_job(self, *args):
        self.cli("run", "weaken" if "--protect-tests" in args else "ok",
                 "--job", "test-job", "--agent", "dsh", "--quiet",
                 "--cwd", str(self.cwd), *args,
                 code=1 if "--protect-tests" in args else 0)
        return self.h / "jobs" / "test-job"

    def test_python39_and_all_help(self):
        tree = ast.parse(CLI.read_text("utf-8"), feature_version=(3, 9))
        helps = [node.args[0].value for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                 and node.func.id == "add" and node.args and isinstance(node.args[0], ast.Constant)
                 and isinstance(node.args[0].value, str)]
        self.assertGreater(len(helps), 20)
        for name in helps:
            with self.subTest(command=name):
                self.cli(name, "--help")

    def test_receipt_detects_changes_without_running_gate(self):
        (self.cwd / "code.py").write_text("value = 1\n")
        # --check 不应执行带副作用的 gate。
        d = self.run_job("--verify", "echo ran >> calls.txt", "--expect", "code.py")
        self.cli("verify", d.name, "--check")
        self.assertEqual((self.cwd / "calls.txt").read_text(), "ran\n")
        (self.cwd / "code.py").write_text("value = 2\n")
        self.assertIn('"stale"', self.cli("verify", d.name, "--check", code=1).stdout)
        self.cli("verify", d.name)
        self.cli("verify", d.name, "--check")
        (self.cwd / "new.py").write_text("new = True\n")
        self.cli("verify", d.name, "--check", code=1)
        self.cli("verify", d.name, "--cmd", "false", code=1)
        self.assertEqual(sw.load_meta(d)["state"], "settled")
        self.cli("verify", d.name, "--check", code=1)

    def test_git_ignores_cache_but_hashes_explicit_artifact(self):
        subprocess.run(["git", "init", "-q", str(self.cwd)], check=True)
        (self.cwd / ".gitignore").write_text("cache/\noutput/\n")
        (self.cwd / "cache").mkdir()
        (self.cwd / "output").mkdir()
        artifact = self.cwd / "output" / "result.txt"
        artifact.write_text("one")
        d = self.run_job("--verify", "true", "--expect", "output/*.txt")
        (self.cwd / "cache" / "temp").write_text("irrelevant")
        self.cli("verify", d.name, "--check")
        artifact.write_text("two")
        self.cli("verify", d.name, "--check", code=1)

    def test_legacy_receipt_needs_new_verification(self):
        d, meta = self.job()
        meta.update(state="verified", verdict={"verdict": "pass"})
        sw.save_meta(d, meta)
        (d / "verdict.json").write_text('{"verdict":"pass","cmd":"true"}')
        self.cli("verify", d.name, "--check", code=1)
        self.cli("verify", d.name)
        self.cli("verify", d.name, "--check")

    def test_state_inside_workspace_does_not_invalidate_receipt(self):
        self.h = self.cwd
        self.env["SW_HOME"] = str(self.h)
        d = self.run_job("--verify", "true")
        self.cli("verify", d.name, "--check")
        (self.cwd / "user.txt").write_text("changed")
        self.cli("verify", d.name, "--check", code=1)

    def test_workspace_inside_state_root_is_still_fingerprinted(self):
        file = self.cwd / "code.py"
        file.write_text("value = 1\n")
        before = sw.workspace_evidence(str(self.cwd), self.base, [])
        file.write_text("value = 2\n")
        self.assertNotEqual(before, sw.workspace_evidence(str(self.cwd), self.base, []))
        self.assertEqual(before["files"], 1)

    def test_weakened_tests_block_acceptance_and_waiver_is_recorded(self):
        (self.cwd / "test_value.py").write_text("def test_value():\n    assert 1 == 1\n")
        d = self.run_job("--protect-tests", "--verify", "true")
        receipt = sw.load_json(d / "verdict.json")
        self.assertIn("assertion count decreased", str(receipt["test_audit"]))
        self.assertFalse(receipt["test_changes_approved"])
        self.cli("verify", d.name, "--allow-test-changes")
        self.assertTrue(sw.load_json(d / "verdict.json")["test_changes_approved"])
        self.cli("verify", d.name, "--check")
        # waiver 仅属于本次验收，普通复跑仍审计基线。
        self.cli("verify", d.name, code=1)

    def test_audit_deletions_markers_and_legitimate_additions(self):
        test = self.cwd / "value.test.js"
        test.write_text("test('works', () => { expect(1).toBe(1) })")
        d, meta = self.job(protect=True)
        (d / "test-baseline.json").write_text(json.dumps({test.name: sw.test_metrics(test)}))
        test.write_text("test.only('works', () => { expect(1).toBe(1) })")
        self.assertIn("skip/only/todo", str(sw.audit_tests(self.h, d, meta)))
        test.unlink()
        self.assertIn("test file removed", str(sw.audit_tests(self.h, d, meta)))
        test.write_text("test('works', () => { expect(1).toBe(1) });\n"
                        "test('new', () => { expect(2).toBe(2) })")
        self.assertEqual(sw.audit_tests(self.h, d, meta)["warnings"], [])

    def test_continue_clears_old_results_and_rejects_active_job(self):
        for sid in (None, "session"):
            with self.subTest(session=sid):
                d, meta = self.job()
                meta.update(session_id=sid, review={"verdict": "pass"}, verdict={"verdict": "pass"})
                sw.save_meta(d, meta)
                args = types.SimpleNamespace(home=str(self.h), job=d.name,
                                             message="fix", session_id=None)
                with patch.object(sw, "spawn_round") as spawn, contextlib.redirect_stdout(io.StringIO()):
                    sw.cmd_continue(args)
                    spawn.assert_called_once()
                    current = sw.load_meta(d)
                    self.assertEqual(current["state"], "queued")
                    self.assertIsNone(current["review"])
                    self.assertIsNone(current["verdict"])
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        sw.cmd_continue(args)
                import shutil
                shutil.rmtree(d)

    def test_cli_continue_runs_fresh_gate_and_preserves_session(self):
        d = self.run_job("--verify", "echo ran >> calls.txt")
        meta = sw.load_meta(d)
        meta["review"] = {"verdict": "pass"}
        sw.save_meta(d, meta)
        self.cli("continue", d.name, "ok")
        self.wait_for(lambda: sw.load_meta(d).get("state") == "verified")
        current = sw.load_meta(d)
        self.assertEqual(len(current["rounds"]), 2)
        self.assertEqual(current["session_id"], "offline-session")
        self.assertIsNone(current["review"])
        self.assertEqual((self.cwd / "calls.txt").read_text(), "ran\nran\n")
        self.cli("verify", d.name, "--check")

    def test_stale_launcher_and_pipeline_race_cannot_spawn(self):
        d, meta = self.job()
        meta.update(state="queued", rounds=[{"n": 1}, {"n": 2}])
        sw.save_meta(d, meta)
        with patch.object(sw, "_run_round") as runner:
            args = types.SimpleNamespace(home=str(self.h), job=d.name, round=1, session_id=None)
            self.assertEqual(sw.cmd__run(args), 1)
            runner.assert_not_called()
        args = types.SimpleNamespace(home=str(self.h), job=d.name, message="fix",
                                     session_id=None, pipeline_round=1, pipeline_reason="verify_fail")
        with patch.object(sw, "spawn_round") as spawn:
            self.assertEqual(sw.cmd_continue(args), 1)
            spawn.assert_not_called()

    def test_pipeline_retries_failed_gate_once_using_same_test_baseline(self):
        (self.cwd / "test_value.py").write_text("def test_value():\n    assert True\n")
        sw.agent_init_offset(self.h)
        d = self.run_job("--verify", "true", "--protect-tests")
        baseline = (d / "test-baseline.json").read_bytes()
        self.cli("agent", "tick")
        self.wait_for(lambda: sw.load_meta(d).get("state") == "settled"
                      and len(sw.load_meta(d)["rounds"]) == 2
                      and bool(sw.load_meta(d).get("verdict"))
                      and not sw.load_meta(d).get("verification_pid"))
        self.cli("agent", "tick")
        self.cli("agent", "tick")
        meta = sw.load_meta(d)
        self.assertEqual(len(meta["rounds"]), 2)
        self.assertEqual(meta["pipeline"]["continued"], 1)
        self.assertEqual(meta["verdict"]["verdict"], "fail")
        self.assertEqual((d / "test-baseline.json").read_bytes(), baseline)

    def test_verification_prevents_overlapping_continue(self):
        d, meta = self.job()
        meta["verification_pid"] = os.getpid()
        sw.save_meta(d, meta)
        self.cli("continue", d.name, "fix", code=2)
        meta.update(state="running", pid=None)
        sw.save_meta(d, meta)
        self.cli("verify", d.name, code=2)

    def test_missing_engine_settles_foreground_job(self):
        # build_headless_cmd 只在本次调用中替换，触发真实 Popen ENOENT。
        with patch.object(sw, "build_headless_cmd", return_value=[str(self.base / "missing")]), \
                patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()):
            rc = sw.main(["run", "ok", "--cwd", str(self.cwd), "--agent", "dsh", "--job", "missing"])
        self.assertEqual(rc, 1)
        meta = sw.load_meta(self.h / "jobs" / "missing")
        self.assertEqual((meta["state"], meta["outcome"]), ("settled", "error"))

    def test_settle_is_emitted_after_gate(self):
        self.run_job("--verify", "true")
        events = sw.read_jsonl(self.h / "registry.jsonl")
        names = [ev["event"] for ev in events]
        self.assertLess(names.index("verify"), names.index("settle"))
        self.assertEqual(events[-1]["state"], "verified")

    def test_wait_includes_slow_automatic_gate(self):
        p = subprocess.Popen([sys.executable, str(CLI), "run", "ok", "--job", "slow-gate",
                              "--agent", "dsh", "--quiet", "--verify", "sleep 1; false"],
                             cwd=str(self.cwd), env=self.env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        try:
            d = self.h / "jobs" / "slow-gate"
            self.wait_for(lambda: (d / "meta.json").exists()
                          and bool(sw.load_meta(d).get("verification_pid")))
            self.cli("wait", d.name, "--timeout", "10", code=1)
            self.assertEqual(sw.load_meta(d)["verdict"]["verdict"], "fail")
            self.assertEqual(p.wait(timeout=10), 1)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()

    def test_event_cursor_first_start_partial_utf8_restart_and_failure(self):
        reg = self.h / "registry.jsonl"
        reg.write_bytes(b'{"event":"old"}\n')
        seen = []
        with patch.object(sw, "handle_event", side_effect=lambda h, ev, cfg: seen.append(ev)):
            self.assertEqual(sw.agent_tick(self.h), 0)
            start = sw.agent_init_offset(self.h)
            data = json.dumps({"event": "新事件"}, ensure_ascii=False).encode() + b"\n"
            with reg.open("ab") as f:
                f.write(data[:-3])
            self.assertEqual(sw.agent_tick(self.h), 0)
            self.assertEqual(sw.agent_init_offset(self.h), start)
            with reg.open("ab") as f:
                f.write(data[-3:])
            self.assertEqual(sw.agent_tick(self.h), 1)
            self.assertEqual(seen, [{"event": "新事件"}])
            self.assertEqual(sw.agent_tick(self.h), 0)
        committed = sw.agent_init_offset(self.h)
        sw.append_jsonl(reg, {"event": "retry"})
        with patch.object(sw, "handle_event", side_effect=RuntimeError("retry")):
            self.assertEqual(sw.agent_tick(self.h), 0)
        self.assertEqual(sw.agent_init_offset(self.h), committed)
        with patch.object(sw, "handle_event") as handler:
            self.assertEqual(sw.agent_tick(self.h), 1)
            handler.assert_called_once()

    def test_event_consumers_serialize_and_skip_malformed_lines(self):
        sw.agent_init_offset(self.h)
        reg = self.h / "registry.jsonl"
        reg.write_bytes(b'broken\n[]\n{"event":"new"}\n')
        seen = []
        with patch.object(sw, "handle_event", side_effect=lambda *args: seen.append(args[1])):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [pool.submit(sw.agent_tick, self.h) for _ in range(2)]
                self.assertEqual(sum(f.result(timeout=5) for f in results), 1)
        self.assertEqual(seen, [{"event": "new"}])
        self.assertEqual(len(sw.read_jsonl(self.h / "pipeline.jsonl")), 2)

    def test_stale_round_and_canceled_events_do_not_retry(self):
        d, meta = self.job()
        meta.update(outcome="failed", rounds=[{"n": 1}, {"n": 2}])
        sw.save_meta(d, meta)
        with patch.object(sw, "_continue_job") as continuation:
            sw.handle_event(self.h, {"job": d.name, "event": "settle", "round": 1},
                            {"autoContinueOnVerifyFail": 1})
            meta.update(state="canceled", outcome="canceled")
            sw.save_meta(d, meta)
            sw.handle_event(self.h, {"job": d.name, "event": "settle", "round": 2},
                            {"autoContinueOnVerifyFail": 1})
            continuation.assert_not_called()

    def test_late_watcher_cannot_overwrite_cancel_or_new_round(self):
        d, meta = self.job()
        stale = copy.deepcopy(meta)
        meta.update(state="canceled", outcome="canceled")
        sw.save_meta(d, meta)
        sw.save_meta(d, stale)
        self.assertEqual(sw.load_meta(d)["state"], "canceled")
        meta.update(state="queued", outcome=None, rounds=[{"n": 1}, {"n": 2}])
        sw.save_meta(d, meta)
        sw.save_meta(d, stale)
        self.assertEqual(sw.load_meta(d)["state"], "queued")

    def wait_for(self, condition, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail("timed out waiting for offline worker")

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_cancel_and_timeout_kill_term_resistant_descendants(self):
        def alive(pid):
            p = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
            return p.returncode == 0 and bool(p.stdout.strip()) and not p.stdout.strip().startswith("Z")

        for timeout in (0, 2):
            with self.subTest(timeout=timeout):
                job = "long-" + str(timeout)
                p = subprocess.Popen([sys.executable, str(CLI), "run", "long", "--job", job,
                                      "--agent", "dsh", "--quiet", "--timeout", str(timeout)],
                                     cwd=str(self.cwd), env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                child = None
                try:
                    self.wait_for(lambda: (self.cwd / "child.ready").exists())
                    child = int((self.cwd / "child.pid").read_text())
                    d = self.h / "jobs" / job
                    meta = sw.load_meta(d)
                    self.assertEqual(meta["pgid"], meta["pid"])
                    self.assertNotEqual(meta["pgid"], os.getpgrp())
                    if not timeout:
                        self.cli("cancel", job)
                    self.assertEqual(p.wait(timeout=12), 1)
                    self.wait_for(lambda: not alive(child))
                    meta = sw.load_meta(d)
                    self.assertEqual(meta["outcome"], "timeout" if timeout else "canceled")
                    if not timeout:
                        self.assertEqual(meta["state"], "canceled")
                        self.cli("cancel", job)
                    self.assertTrue(alive(os.getpid()))
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait()
                    if child and alive(child):
                        os.kill(child, signal.SIGKILL)
                    for name in ("child.pid", "child.ready"):
                        (self.cwd / name).unlink(missing_ok=True)

    def test_legacy_cancel_never_signals_inherited_group_and_identity_guard(self):
        with patch.object(sw.os, "killpg") as group, patch.object(sw.os, "kill") as kill, \
                patch.object(sw, "job_alive", return_value=False):
            sw.stop_worker({"pid": 12345})
            kill.assert_called_once_with(12345, signal.SIGTERM)
            group.assert_not_called()
        with patch.object(sw, "job_alive", return_value=True), \
                patch.object(sw, "process_started", return_value="reused"), \
                patch.object(sw.os, "kill") as kill, self.assertRaises(RuntimeError):
            sw.stop_worker({"pid": 12345, "process_started": "original"})
        kill.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
