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
import shlex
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
if task == "edit":
    Path("code.py").write_text("value = 2\n")
    Path("old.txt").unlink(missing_ok=True)
    Path("new.txt").write_text("created")
if task == "new-failure":
    Path("regression.txt").write_text("new failure")
if task in ("counter", "slow-counter"):
    count = Path("runs.txt")
    count.write_text(str(int(count.read_text()) + 1) if count.exists() else "1")
if task in ("slow", "slow-counter"):
    Path("slow.ready").write_text("ready")
    time.sleep(1.5)
if task == "capture-noisy":
    sys.stderr.write("x" * 200000)
    sys.stderr.flush()
if task == "capture-failed-pass":
    print(json.dumps({"type":"final","text":"VERDICT: PASS"}), flush=True)
    sys.exit(1)
if task == "capture-mutating-pass":
    Path("review-mutated.txt").write_text("changed")
    print(json.dumps({"type":"final","text":"VERDICT: PASS"}), flush=True)
    sys.exit(0)
if task == "capture-silent":
    time.sleep(120)
if task == "weaken-config":
    Path("pytest.ini").write_text("[pytest]\naddopts = --ignore=tests/critical\n")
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


    def start(self, task, *args, job="test-job", code=0):
        self.cli("run", task, "--job", job, "--agent", "dsh", "--quiet", *args, code=code)
        return self.h / "jobs" / job

    def baseline_runner(self, recognized=True):
        script = self.cwd / "runner.py"
        script.write_text("import sys\nfrom pathlib import Path\n"
                          + ("print('FAILED tests/test_old.py::test_old - broken')\n" if recognized else "print('unknown error')\n")
                          + "if Path('regression.txt').exists():\n    print('FAILED tests/test_new.py::test_new - broken')\n"
                          + "sys.exit(1)\n")
        return shlex.quote(sys.executable) + " runner.py"

    def test_baseline_classifies_preexisting_without_implicit_pass(self):
        command = self.baseline_runner()
        d = self.start("ok", "--baseline", "--verify", command, code=1)
        receipt = sw.load_json(d / "verdict.json")
        self.assertEqual(receipt["baseline_comparison"]["classification"], "preexisting")
        self.assertEqual(receipt["verdict"], "fail")

    def test_baseline_explicit_allow_and_new_failure(self):
        command = self.baseline_runner()
        d = self.start("ok", "--baseline", "--verify", command, "--allow-preexisting", job="old")
        receipt = sw.load_json(d / "verdict.json")
        self.assertTrue(receipt["preexisting_accepted"])
        self.assertEqual(receipt["exit"], 1)
        self.cli("verify", d.name, "--check")
        d = self.start("new-failure", "--baseline", "--verify", command, "--allow-preexisting", job="new", code=1)
        self.assertEqual(sw.load_json(d / "verdict.json")["baseline_comparison"]["classification"], "new_failures")

    def test_unknown_baseline_and_changed_command_stay_failed(self):
        command = self.baseline_runner(recognized=False)
        d = self.start("ok", "--baseline", "--verify", command, "--allow-preexisting", code=1)
        self.assertEqual(sw.load_json(d / "verdict.json")["baseline_comparison"]["classification"], "unknown")
        command = self.baseline_runner()
        self.cli("verify", d.name, "--cmd", command + " --different", code=1)
        self.assertFalse(sw.load_json(d / "verdict.json")["baseline_comparison"]["same_command"])

    def test_snapshot_scope_and_restore_preserve_original_dirty_files(self):
        subprocess.run(["git", "init", "-q", str(self.cwd)], check=True)
        (self.cwd / "code.py").write_text("committed content\n")
        subprocess.run(["git", "add", "code.py"], cwd=str(self.cwd), check=True)
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Offline Test",
                        "-c", "user.email=offline@example.invalid", "commit", "-qm", "baseline"],
                       cwd=str(self.cwd), check=True)
        (self.cwd / "code.py").write_text("original dirty content\n")
        (self.cwd / "code.py").chmod(0o755)
        (self.cwd / "old.txt").write_text("keep me")
        d = self.start("edit", "--snapshot", "--scope", "code.py", "--verify", "true", code=1)
        receipt = sw.load_json(d / "verdict.json")
        self.assertFalse(receipt["scope_ok"])
        preview = json.loads(self.cli("diff", d.name, code=1).stdout)
        self.assertEqual(preview["outside_scope"], ["new.txt", "old.txt"])
        self.cli("restore", d.name)
        self.assertTrue((self.cwd / "new.txt").exists())
        result = json.loads(self.cli("restore", d.name, "--apply").stdout)
        self.assertTrue(Path(result["backup"]).is_dir())
        self.assertEqual((self.cwd / "code.py").read_text(), "original dirty content\n")
        self.assertEqual((self.cwd / "code.py").stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.cwd / "old.txt").read_text(), "keep me")
        self.assertFalse((self.cwd / "new.txt").exists())
        self.assertIsNone(sw.load_meta(d)["verdict"])

    def test_restore_refuses_later_edits_even_after_diff(self):
        (self.cwd / "code.py").write_text("before")
        d = self.start("edit", "--snapshot")
        (self.cwd / "code.py").write_text("user changed this after delivery")
        self.cli("diff", d.name)
        self.cli("restore", d.name, "--apply", code=2)
        self.assertEqual((self.cwd / "code.py").read_text(), "user changed this after delivery")

    def test_snapshot_limits_fail_before_worker(self):
        (self.cwd / "big.bin").write_bytes(b"x" * (1024 * 1024 + 1))
        d = self.start("counter", "--snapshot", "--snapshot-max-mb", "1", code=1)
        self.assertFalse((self.cwd / "runs.txt").exists())
        self.assertIn("snapshot limit", sw.load_meta(d)["result"]["preview"])

    def test_test_config_weakening_and_strict_command(self):
        (self.cwd / "pytest.ini").write_text("[pytest]\n")
        d = self.start("weaken-config", "--protect-tests", "--verify", "true", code=1)
        self.assertIn("test ignore/selection", str(sw.load_json(d / "verdict.json")["test_audit"]))
        for command in ("pytest -k fast", "pytest --passWithNoTests", "pytest; true", "echo good"):
            self.cli("run", "counter", "--strict-tests", "--verify", command, code=2)
        self.assertFalse((self.cwd / "runs.txt").exists())

    def test_request_replay_and_conflict_do_not_execute_twice(self):
        args = ("--request-id", "request-1", "--verify", "true")
        d = self.start("counter", *args)
        out = self.cli("run", "counter", "--job", d.name, "--agent", "dsh", "--quiet", *args)
        self.assertTrue(json.loads(out.stdout)["replayed"])
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
        self.cli("run", "different", "--job", d.name, "--agent", "dsh", "--quiet", *args, code=2)
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")

    def test_concurrent_requests_launch_only_one_worker(self):
        args = [sys.executable, str(CLI), "run", "slow-counter", "--request-id", "same-id",
                "--agent", "dsh", "--quiet"]
        processes = [subprocess.Popen(args, cwd=str(self.cwd), env=self.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(2)]
        try:
            codes = [p.wait(timeout=10) for p in processes]
            self.assertIn(0, codes)
            self.assertTrue(set(codes) <= {0, 3})
            self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
            self.assertEqual(len(list((self.h / "jobs").iterdir())), 1)
        finally:
            for p in processes:
                if p.poll() is None:
                    p.kill()
                    p.wait()

    def test_scope_without_gate_still_blocks_success(self):
        d = self.start("edit", "--scope", "code.py", code=1)
        self.assertFalse(sw.load_meta(d)["verdict"]["scope_ok"])

    def test_pending_request_never_resubmits_and_continue_replay(self):
        d = self.start("ok", "--verify", "true")
        self.cli("continue", d.name, "counter", "--request-id", "continue-1")
        self.cli("continue", d.name, "counter", "--request-id", "continue-1")
        self.wait_for(lambda: sw.load_meta(d).get("state") == "verified")
        self.assertEqual(len(sw.load_meta(d)["rounds"]), 2)
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
        # 模拟副作用发生前后被中断的准入：不靠重试猜测结果。
        args = types.SimpleNamespace(home=str(self.h), job="pending", request_id="pending-1", func=lambda a: (_ for _ in ()).throw(OSError("crash")))
        with self.assertRaises(OSError):
            sw.request_command(args)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sw.request_command(args), 3)

    def test_notice_dedup_ack_and_owner_file_collision(self):
        d, meta = self.job()
        meta.update(owner="a/b", target="a/b")
        for _ in range(3):
            sw.emit_notice(self.h, d, meta)
        p = sw.notice_path(self.h, "a/b")
        rows = sw.read_jsonl(p)
        self.assertEqual(len(rows), 1)
        other = dict(meta, owner="a?b", job="other")
        sw.emit_notice(self.h, d, other)
        notice_id = rows[0]["id"]
        self.cli("inbox", "--owner", "a/b", "--ack-id", notice_id)
        self.cli("inbox", "--owner", "a/b", "--ack-id", notice_id)
        self.assertEqual(json.loads(self.cli("inbox", "--owner", "a/b").stdout)["count"], 0)
        self.assertEqual(json.loads(self.cli("inbox", "--owner", "a?b").stdout)["count"], 1)
        self.assertEqual(sw.notice_stats(self.h)[1], {"a?b": 1})

    def test_owner_overview_does_not_include_suffix_or_other_jobs(self):
        d, meta = self.job()
        meta["owner"] = "long-owner"
        sw.save_meta(d, meta)
        sw.emit_notice(self.h, d, meta)
        view = sw.build_overview(self.h, owner="owner")
        self.assertEqual(view["jobs"], [])
        self.assertEqual(view["unread"]["byOwner"], {"owner": 0})
        self.assertEqual(len(sw.build_overview(self.h, owner="long-owner")["jobs"]), 1)

    def test_event_pages_are_bounded_resume_partial_and_keep_consumer_cursor(self):
        sw.agent_init_offset(self.h)
        path = self.h / "registry.jsonl"
        for n in range(4):
            sw.append_jsonl(path, {"event": "test", "job": "a" if n % 2 else "b", "n": n})
        first = json.loads(self.cli("events", "--limit", "2").stdout)
        self.assertEqual(len(first["events"]), 2)
        second = json.loads(self.cli("events", "--cursor", str(first["cursor"])).stdout)
        self.assertEqual([r["n"] for r in second["events"]], [2, 3])
        with path.open("ab") as f:
            f.write(b'{"event":"partial"')
        result = sw.event_page(self.h, second["cursor"])
        self.assertEqual(result["cursor"], second["cursor"])
        with path.open("ab") as f:
            f.write(b'}\n')
        self.assertEqual(sw.event_page(self.h, result["cursor"])["events"][0]["event"], "partial")
        self.assertEqual((self.h / "agent.offset").read_text(), "0")
        self.cli("events", "--cursor", "1", code=2)

    def test_admin_and_prune_protect_active_pinned_and_unread(self):
        d = self.start("ok", "--verify", "true")
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.cli("inbox", "--ack")
        self.cli("admin", d.name, "pin")
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.cli("admin", d.name, "archive")
        self.assertEqual(json.loads(self.cli("list").stdout), [])
        self.assertEqual(len(json.loads(self.cli("list", "--all").stdout)), 1)
        self.cli("admin", d.name, "retire")
        self.cli("continue", d.name, "counter", code=2)
        self.cli("admin", d.name, "unpin")
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())
        d, meta = self.job()
        meta.update(state="running", created="2000-01-01T00:00:00+00:00")
        sw.save_meta(d, meta)
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())

    def test_confirmation_requires_fresh_gate_and_is_reset_on_verify(self):
        d = self.start("ok", "--verify", "true")
        self.cli("confirm", d.name, "--note", "reviewed")
        self.assertEqual(sw.load_meta(d)["confirmation"]["note"], "reviewed")
        self.cli("verify", d.name)
        self.assertIsNone(sw.load_meta(d)["confirmation"])
        (self.cwd / "later.py").write_text("changed")
        self.cli("confirm", d.name, code=2)

    def test_metrics_leave_missing_usage_and_durations_unknown(self):
        self.job()
        report = json.loads(self.cli("metrics").stdout)
        self.assertIsNone(report["cost"])
        self.assertIsNone(report["tokens"])
        self.assertIsNone(report["pass_rate"])
        self.assertIsNone(report["median_seconds"])

    def test_plan_and_review_default_to_dsh(self):
        self.job()
        with patch.dict(os.environ, self.env), patch.object(sw, "_spawn_bg", return_value=123) as spawn, contextlib.redirect_stdout(io.StringIO()):
            sw.main(["review", "test-job", "--bg"])
            self.assertEqual(spawn.call_args.args[1][3], "dsh")
            sw.main(["plan", "goal", "--bg"])
            self.assertEqual(spawn.call_args.args[1][3], "dsh")
        self.assertEqual(sw.pipeline_config(self.h)["reviewAgent"], "dsh")

    def test_exclusive_queue_can_cancel_without_launching(self):
        processes = []
        try:
            for job, task in (("first", "slow"), ("second", "counter")):
                p = subprocess.Popen([sys.executable, str(CLI), "run", task, "--job", job,
                                      "--agent", "dsh", "--quiet", "--exclusive"], cwd=str(self.cwd),
                                     env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                processes.append(p)
                if job == "first":
                    self.wait_for(lambda: (self.cwd / "slow.ready").exists())
            d = self.h / "jobs" / "second"
            self.wait_for(lambda: (d / "meta.json").exists())
            self.assertEqual(sw.load_meta(d)["state"], "queued")
            self.cli("cancel", "second")
            self.assertEqual(processes[1].wait(timeout=5), 1)
            self.assertEqual(processes[0].wait(timeout=5), 0)
            self.assertFalse((self.cwd / "runs.txt").exists())
        finally:
            for p in processes:
                if p.poll() is None:
                    p.kill()
                    p.wait()

    def test_configured_provider_beats_auto_tier_and_explicit_engine_wins(self):
        (self.h / "worker-lean.yml").write_text("old opencode overlay")
        sw.update_config(self.h, "worker.provider", "qwen")
        with patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()):
            sw.main(["run", "ok", "--cwd", str(self.cwd), "--job", "provider-test", "--quiet"])
        meta = sw.load_meta(self.h / "jobs" / "provider-test")
        self.assertEqual(meta["provider"], "qwen")
        self.assertIn("qwen-token-plan-cn", Path(meta["patch"]).read_text())
        settings = sw.execution_settings(self.h, self.base, types.SimpleNamespace(agent="codex"))
        self.assertEqual(settings["agent"], "codex")
        self.assertIsNone(settings["provider"])
        sw.update_config(self.h, "worker.patch", str(self.h / "worker-lean.yml"))
        settings = sw.execution_settings(self.h, self.base, types.SimpleNamespace(agent="dsh", provider="qwen"))
        self.assertIn("qwen-token-plan-cn", Path(settings["patch"]).read_text())

    def test_plan_review_background_forward_all_overrides(self):
        self.job()
        with patch.dict(os.environ, self.env), patch.object(sw, "_spawn_bg", return_value=123) as spawn, contextlib.redirect_stdout(io.StringIO()):
            for command in ("plan", "review"):
                sw.main([command, "test-job", "--bg", "--model", "custom-model", "--effort", "high", "--provider", "qwen"])
                argv = spawn.call_args.args[1]
                for flag, value in (("--model", "custom-model"), ("--effort", "high"), ("--provider", "qwen")):
                    self.assertEqual(argv[argv.index(flag) + 1], value)

    def test_invalid_settings_do_not_leave_a_broken_job(self):
        sw.update_config(self.h, "worker.provider", "unknown-route")
        self.cli("run", "ok", "--job", "bad", code=2)
        self.assertFalse((self.h / "jobs" / "bad").exists())

    def test_capture_handles_noisy_stderr_and_silent_timeout(self):
        with patch.dict(os.environ, self.env):
            result = sw.run_agent_capture("dsh", str(self.cwd), "capture-noisy", h=self.h)
            self.assertEqual(result["code"], 0)
            self.assertEqual(result["text"], "DONE")
            self.assertEqual(len(result["stderr"]), 3000)
            start = time.monotonic()
            result = sw.run_agent_capture("dsh", str(self.cwd), "capture-silent", h=self.h, timeout=0.2)
            self.assertEqual(result["error"], "timeout")
            self.assertLess(time.monotonic() - start, 5)

    def test_review_does_not_trust_pass_text_after_nonzero_exit(self):
        self.job()
        self.cli("review", "test-job", "--prompt", "capture-failed-pass", code=1)
        meta = sw.load_meta(self.h / "jobs" / "test-job")
        self.assertEqual(meta["review"]["verdict"], "error")
        self.cli("plan", "goal", "--prompt", "capture-failed-pass", code=1)

    def test_review_rejects_workspace_changed_during_capture(self):
        self.job()
        self.cli("review", "test-job", "--prompt", "capture-mutating-pass", code=1)
        meta = sw.load_meta(self.h / "jobs" / "test-job")
        self.assertEqual(meta["review"]["verdict"], "error")
        self.assertIn("workspace changed", (self.h / "jobs/test-job/review.md").read_text())

    def test_late_review_cannot_replace_new_round_review_file(self):
        d, meta = self.job()
        logs = self.h / "captures" / "old-review"
        logs.mkdir(parents=True)

        def next_round(*args, **kwargs):
            current = sw.load_meta(d)
            current["rounds"].append({"n": 2})
            current["state"] = "queued"
            sw.save_meta(d, current)
            return {"text": "VERDICT: PASS", "code": 0, "error": None,
                    "session": None, "secs": 0, "logs": str(logs)}

        with patch.dict(os.environ, self.env), patch.object(sw, "run_agent_capture", side_effect=next_round), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            sw.main(["review", d.name])
        self.assertFalse((d / "review.md").exists())
        self.assertTrue((logs / "review.md").exists())
        self.assertIsNone(sw.load_meta(d).get("review"))

    def test_copy_isolation_and_apply_do_not_overwrite_later_edits(self):
        (self.cwd / "code.py").write_text("dirty starting code")
        (self.cwd / "old.txt").write_text("original")
        d = self.start("edit", "--isolate", "copy", "--verify", "true")
        meta = sw.load_meta(d)
        self.assertEqual((self.cwd / "code.py").read_text(), "dirty starting code")
        self.assertTrue((self.cwd / "old.txt").exists())
        self.assertFalse((self.cwd / "new.txt").exists())
        self.assertEqual(Path(meta["cwd"]), d / "workspace")
        self.cli("apply", d.name)
        (self.cwd / "code.py").write_text("later user edit")
        self.cli("apply", d.name, "--apply", code=1)
        self.assertEqual((self.cwd / "code.py").read_text(), "later user edit")
        (self.cwd / "code.py").write_text("dirty starting code")
        result = json.loads(self.cli("apply", d.name, "--apply", "--verify-origin").stdout)
        self.assertEqual(result["state"], "verified")
        self.assertTrue(Path(result["backup"]).is_dir())
        self.assertEqual((self.cwd / "code.py").read_text(), "value = 2\n")
        self.assertFalse((self.cwd / "old.txt").exists())
        self.assertTrue((self.cwd / "new.txt").exists())
        self.assertTrue(json.loads(self.cli("apply", d.name, "--apply").stdout)["replayed"])

    def test_isolation_rejects_stale_delivery_and_uncertain_apply(self):
        d = self.start("edit", "--isolate", "copy", "--verify", "true")
        (d / "workspace" / "code.py").write_text("changed after gate")
        self.cli("apply", d.name, "--apply", code=2)
        self.cli("verify", d.name)
        (d / "integration.json").write_text('{"state":"applying"}')
        self.cli("apply", d.name, "--apply", code=2)
        self.assertFalse((self.cwd / "code.py").exists())

    def test_git_isolation_keeps_dirty_origin_and_cleans_up_worktree(self):
        subprocess.run(["git", "init", "-q", str(self.cwd)], check=True)
        (self.cwd / "code.py").write_text("committed")
        (self.cwd / "deleted.py").write_text("committed then deleted")
        subprocess.run(["git", "add", "."], cwd=str(self.cwd), check=True)
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Offline Test",
                        "-c", "user.email=offline@example.invalid", "commit", "-qm", "baseline"], cwd=str(self.cwd), check=True)
        (self.cwd / "deleted.py").unlink()
        (self.cwd / "code.py").write_text("dirty")
        d = self.start("edit", "--isolate", "git", "--verify", "true")
        self.assertEqual((self.cwd / "code.py").read_text(), "dirty")
        self.assertFalse((d / "workspace" / "deleted.py").exists())
        self.cli("apply", d.name, "--apply", "--verify-origin")
        self.assertEqual((self.cwd / "code.py").read_text(), "value = 2\n")
        self.cli("inbox", "--ack")
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())
        trees = sw.git_value(self.cwd, ["worktree", "list", "--porcelain"])
        self.assertNotIn(str(d / "workspace"), trees)

    def test_unapply_refuses_later_changes_then_restores_dirty_start(self):
        (self.cwd / "code.py").write_text("dirty start")
        d = self.start("edit", "--isolate", "copy", "--verify", "true")
        self.cli("apply", d.name, "--apply")
        (self.cwd / "code.py").write_text("later edit")
        self.cli("unapply", d.name, "--apply", code=1)
        (self.cwd / "code.py").write_text("value = 2\n")
        self.cli("unapply", d.name)
        self.assertTrue((self.cwd / "new.txt").exists())
        self.cli("unapply", d.name, "--apply")
        self.assertEqual((self.cwd / "code.py").read_text(), "dirty start")
        self.assertFalse((self.cwd / "new.txt").exists())
        self.assertTrue(json.loads(self.cli("unapply", d.name, "--apply").stdout)["replayed"])
        self.cli("apply", d.name, "--apply", code=2)

    def test_interrupted_apply_can_recover_from_backup_after_explicit_ack(self):
        (self.cwd / "code.py").write_text("dirty start")
        d = self.start("edit", "--isolate", "copy", "--verify", "true")
        args = types.SimpleNamespace(home=str(self.h), job=d.name, apply=True, verify_origin=False)
        original = sw.copy_snapshot_file

        def fail_on_origin(source, target):
            if target == self.cwd / "code.py":
                raise OSError("injected disk failure after unlink")
            original(source, target)

        with patch.object(sw, "copy_snapshot_file", side_effect=fail_on_origin), self.assertRaises(OSError):
            sw.cmd_apply(args)
        self.assertEqual(sw.load_json(d / "integration.json")["state"], "applying")
        self.assertFalse((self.cwd / "code.py").exists())
        self.cli("apply", d.name, "--apply", code=2)
        self.cli("unapply", d.name, "--apply", code=2)
        self.cli("unapply", d.name, "--apply", "--ack-uncertain")
        self.assertEqual((self.cwd / "code.py").read_text(), "dirty start")

    def test_concurrent_isolated_deliveries_cannot_overwrite_each_other(self):
        (self.cwd / "code.py").write_text("start")
        for name in ("one", "two"):
            self.start("edit", "--isolate", "copy", "--verify", "true", job=name)
        processes = [subprocess.Popen([sys.executable, str(CLI), "apply", name, "--apply"],
                                     cwd=str(self.cwd), env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for name in ("one", "two")]
        try:
            self.assertEqual(sorted(p.wait(timeout=10) for p in processes), [0, 1])
            self.assertEqual((self.cwd / "code.py").read_text(), "value = 2\n")
        finally:
            for p in processes:
                if p.poll() is None:
                    p.kill()
                    p.wait()


if __name__ == "__main__":
    unittest.main(verbosity=2)
