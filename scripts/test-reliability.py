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
task = task.split("\n\n[SW 验收契约]", 1)[0].split("\n\n[SW 结果协议]", 1)[0].split("\n\n上一轮验收反馈：", 1)[0].strip()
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
if "严格的代码 reviewer" in task:
    if Path("review.delay").exists():
        Path("review.ready").write_text("ready")
        time.sleep(120)
    print(json.dumps({"type":"final","text":"VERDICT: PASS"}), flush=True)
    sys.exit(0)
if task == "queue-a":
    Path("a.txt").write_text("A")
if task == "queue-b":
    assert Path("a.txt").read_text() == "A"
    Path("b.txt").write_text("B")
if task == "queue-fail":
    sys.exit(1)
if task in ("report-ok", "report-fail", "report-invalid"):
    report = {"v": 1, "summary": "all checks passed", "items": [{"name": "test", "status": "passed"}]}
    if task == "report-invalid":
        report["exit"] = 0
    Path(os.environ["SW_REPORT_FILE"]).write_text(json.dumps(report))
    if task == "report-fail":
        sys.exit(7)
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
        # Ambient session ownership must not redirect the CLI's default owner.
        self.env.pop("DSH_SESSION_ID", None)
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

    def test_cli_continue_follow_blocks_until_settle(self):
        """--follow 必须阻塞到本轮 settle/verified，否则后台 job 提前退出、主会话收不到完成通知。"""
        d = self.run_job("--verify", "true")
        meta = sw.load_meta(d)
        meta["review"] = {"verdict": "pass"}
        sw.save_meta(d, meta)
        p = self.cli("continue", d.name, "ok", "--follow", "--timeout", "20")
        self.assertIn("verified", p.stdout)
        self.assertEqual(sw.load_meta(d).get("state"), "verified")
        self.assertEqual(len(sw.load_meta(d)["rounds"]), 2)

    def test_cli_continue_runs_fresh_gate_and_preserves_session(self):
        d = self.run_job("--verify", "echo ran >> calls.txt")
        meta = sw.load_meta(d)
        meta["review"] = {"verdict": "pass"}
        sw.save_meta(d, meta)
        self.cli("continue", d.name, "ok")
        self.wait_for(lambda: sw.load_meta(d).get("state") == "verified")
        self.cli("wait", d.name, "--timeout", "10")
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
            try:
                p = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
            except (OSError, subprocess.SubprocessError):
                # Restricted sandboxes can deny ps; signal 0 still proves liveness.
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return False
                except PermissionError:
                    return True
                return True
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


    def test_group_probe_permission_race_does_not_hide_signal_failure(self):
        with patch.object(sw.os, "killpg", side_effect=[None, PermissionError(1, "reaping"), ProcessLookupError()]) as group, \
                patch.object(sw.time, "sleep"):
            sw.stop_worker({"pid": 12345, "pgid": 12345})
        self.assertEqual(group.call_args_list, [unittest.mock.call(12345, signal.SIGTERM),
                                              unittest.mock.call(12345, 0), unittest.mock.call(12345, 0)])
        with patch.object(sw.os, "killpg", side_effect=PermissionError(1, "denied")), self.assertRaises(PermissionError):
            sw.stop_worker({"pid": 12345, "pgid": 12345})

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
        self.cli("wait", d.name, "--timeout", "10")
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
        rows = sw.notice_page(self.h, "a/b")["notices"]
        self.assertEqual(len(rows), 1)
        other = dict(meta, owner="a?b", job="other")
        sw.emit_notice(self.h, d, other)
        notice_id = rows[0]["id"]
        self.cli("inbox", "--owner", "a/b", "--ack-id", notice_id)
        self.cli("inbox", "--owner", "a/b", "--ack-id", notice_id)
        self.assertEqual(json.loads(self.cli("inbox", "--owner", "a/b").stdout)["count"], 0)
        self.assertEqual(json.loads(self.cli("inbox", "--owner", "a?b").stdout)["count"], 1)
        self.assertEqual(sw.notice_stats(self.h)[1], {"a?b": 1})

    def notice(self, identity, owner="main", read=False, job=None, text="message " * 500):
        return {"id": identity, "owner": owner, "job": job or identity, "kind": "job_settled",
                "round": 1, "state": "verified", "outcome": "ok", "verdict": "pass",
                "ts": "2000-01-01T00:00:00Z", "read": read,
                "template": {"followup": text, "inject": "later"}}

    def test_legacy_notice_import_preserves_owner_ids_read_flags_and_sources(self):
        path = sw.notice_path(self.h, "a/b")
        rows = [self.notice("one", "a/b"), self.notice("two", "a?b", read=True)]
        original = "".join(json.dumps(row) + "\n" for row in rows)
        path.write_text(original)
        first = sw.notice_page(self.h, "a/b")
        self.assertEqual([row["id"] for row in first["notices"]], ["one"])
        self.assertEqual(sw.notice_page(self.h, "a?b")["count"], 0)
        self.cli("inbox", "--owner", "a/b", "--ack-id", "one")
        self.assertEqual(path.read_text(), original)
        with path.open("a") as out:
            out.write(json.dumps(self.notice("three", "a/b")) + "\n")
        self.assertEqual([row["id"] for row in sw.notice_page(self.h, "a/b")["notices"]], ["three"])
        with patch.object(sw, "strict_jsonl", side_effect=AssertionError("unchanged legacy file was rescanned")):
            self.assertEqual(sw.notice_stats(self.h)[0], 1)

    def test_notice_import_rolls_back_corrupt_source_and_retries_without_duplicates(self):
        import sqlite3
        path = sw.notice_path(self.h, "main")
        valid = json.dumps(self.notice("one")) + "\n"
        path.write_text(valid + "broken\n")
        with self.assertRaises(ValueError):
            sw.notice_page(self.h, "main")
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0], 0)
        self.assertEqual(path.read_text(), valid + "broken\n")
        path.write_text(valid)
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 1)
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 1)

    def test_notice_snapshot_pagination_acknowledges_only_returned_page(self):
        for n in range(5):
            sw.put_notice(self.h, self.notice(str(n)))
        first = sw.notice_page(self.h, "main", limit=2, ack=True)
        self.assertEqual(first["unread"], 3)
        self.assertTrue(first["has_more"])
        sw.put_notice(self.h, self.notice("late"))
        second = sw.notice_page(self.h, "main", cursor=first["cursor"], limit=2, ack=True)
        third = sw.notice_page(self.h, "main", cursor=second["cursor"], limit=2, ack=True)
        self.assertEqual([r["id"] for r in first["notices"] + second["notices"] + third["notices"]], list(map(str, range(5))))
        self.assertFalse(third["has_more"])
        self.assertEqual([r["id"] for r in sw.notice_page(self.h, "main")["notices"]], ["late"])
        with self.assertRaises(ValueError):
            sw.notice_page(self.h, "other", cursor=first["cursor"])
        with self.assertRaises(ValueError):
            sw.notice_page(self.h, "main", cursor=first["cursor"], all_=True)
        with self.assertRaises(ValueError):
            sw.notice_page(self.h, "main", ack=True, ack_ids=["not-found"])
        self.assertEqual(sw.notice_page(self.h, "main")["unread"], 1)

    def test_notice_all_pages_have_an_ordered_owner_index_without_changing_identity(self):
        import sqlite3
        sw.put_notice(self.h, self.notice("first", read=True))
        cursor = sw.notice_page(self.h, "main", all_=True)["cursor"]
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("DROP INDEX owner_sequence")
        page = sw.notice_page(self.h, "main", all_=True)
        self.assertEqual(page["cursor"], cursor)
        with sw.notice_store(self.h) as db:
            plan = " ".join(str(row[3]) for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM notices WHERE owner=? AND seq>? AND seq<=? ORDER BY seq LIMIT ?", ("main", 0, 100, 10)))
        self.assertIn("owner_sequence", plan)
        self.assertNotIn("TEMP B-TREE", plan)

    def test_concurrent_notice_ack_and_insert_preserve_unread_and_dedup(self):
        for n in range(12):
            sw.put_notice(self.h, self.notice("old-" + str(n)))
        def write(n):
            for _ in range(2):
                sw.put_notice(self.h, self.notice("new-" + str(n)))
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(write, n) for n in range(12)]
            futures.append(pool.submit(sw.notice_page, self.h, "main", ack_ids=["old-" + str(n) for n in range(12)]))
            for future in futures:
                future.result(timeout=15)
        self.assertEqual(sw.notice_page(self.h, "main")["unread"], 12)
        self.assertEqual(sw.maintain_notices(self.h)["after"]["total"], 24)

    def test_notice_transaction_process_crash_rolls_back_without_reset(self):
        sw.put_notice(self.h, self.notice("kept"))
        ready = self.base / "notice.ready"
        code = "import runpy,sys,time;from pathlib import Path;n=runpy.run_path(sys.argv[1]);h=Path(sys.argv[2]);\nwith n['notice_store'](h) as db:\n n['notice_insert'](db,{'id':'uncommitted','owner':'main','job':'pending'});Path(sys.argv[3]).write_text('ready');time.sleep(120)"
        process = subprocess.Popen([sys.executable, "-c", code, str(CLI), str(self.h), str(ready)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.wait_for(ready.exists)
            process.kill(); process.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.kill(); process.wait()
        self.assertEqual([row["id"] for row in sw.notice_page(self.h, "main")["notices"]], ["kept"])

    def test_notice_compression_keeps_payload_ids_cursor_and_unread(self):
        for owner, count in (("a", 6), ("b", 3)):
            for n in range(count):
                sw.put_notice(self.h, self.notice(owner + str(n), owner, read=True))
        sw.put_notice(self.h, self.notice("unread", "a"))
        first = sw.notice_page(self.h, "a", limit=2, all_=True, mode="followup")
        before = sw.maintain_notices(self.h)["after"]
        preview = sw.maintain_notices(self.h, "compact", days=0, keep=2)
        self.assertEqual(preview["selected"], 5)
        self.assertEqual(sw.maintain_notices(self.h)["after"], before)
        applied = sw.maintain_notices(self.h, "compact", apply=True, days=0, keep=2)
        self.assertEqual(applied["after"]["compressed"], 5)
        self.assertEqual(applied["after"]["unread"], 1)
        rest = sw.notice_page(self.h, "a", cursor=first["cursor"], all_=True, mode="followup")
        self.assertEqual([r["id"] for r in first["notices"] + rest["notices"]], ["a" + str(n) for n in range(6)] + ["unread"])
        self.assertTrue(all(row["message"] == "message " * 500 for row in rest["notices"]))
        sw.put_notice(self.h, self.notice("a0", "a", read=False))
        self.assertEqual(sw.notice_page(self.h, "a")["unread"], 1)

    def test_notice_prune_body_protects_existing_jobs_and_keeps_dedup_tombstones(self):
        d, meta = self.job()
        sw.put_notice(self.h, self.notice("protected", read=True, job=d.name))
        row = self.notice("removable", read=True, job="removed-job")
        sw.put_notice(self.h, row)
        result = sw.maintain_notices(self.h, "compact", apply=True, days=0, keep=0, prune_read=True)
        self.assertEqual(result["selected"], 1)
        self.assertEqual(result["protected"], 1)
        self.assertEqual(result["after"]["tombstones"], 1)
        sw.put_notice(self.h, dict(row, read=False))
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 0)
        tombstone = next(r for r in sw.notice_page(self.h, "main", all_=True)["notices"] if r["id"] == "removable")
        self.assertTrue(tombstone["compacted"])
        self.assertEqual(tombstone["outcome"], "ok")

    def test_notice_legacy_archival_preserves_source_bytes_and_index(self):
        import gzip
        path = sw.notice_path(self.h, "main")
        original = (json.dumps(self.notice("legacy")) + "\n").encode()
        path.write_bytes(original)
        result = sw.maintain_notices(self.h, "compact", apply=True, days=0, keep=0, archive_legacy=True)
        self.assertFalse(path.exists())
        self.assertEqual(gzip.decompress(Path(result["legacy_archives"][0]).read_bytes()), original)
        self.assertEqual(sw.notice_page(self.h, "main")["unread"], 1)
        path.write_bytes(original)
        self.assertEqual(sw.notice_page(self.h, "main")["unread"], 1)

    def test_notice_backup_and_missing_database_never_reset_inbox(self):
        import sqlite3
        sw.put_notice(self.h, self.notice("one"))
        result = sw.maintain_notices(self.h, "backup")
        with sqlite3.connect(result["file"]) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0], 1)
        sw.put_notice(self.h, self.notice("two"))
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 2)
        with self.assertRaises(ValueError):
            sw.maintain_notices(self.h, "backup", file=result["file"])
        path = self.h / "notices/index.sqlite3"
        moved = self.base / "saved.sqlite3"
        path.rename(moved)
        with self.assertRaisesRegex(ValueError, "missing"):
            sw.notice_page(self.h, "main")
        self.assertFalse(path.exists())
        moved.rename(path)
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 2)

    def test_notice_payload_damage_refuses_ack_and_deep_check(self):
        import sqlite3
        sw.put_notice(self.h, self.notice("one"))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}'")
        ack = self.cli("inbox", "--ack", "--owner", "main", code=2)
        self.assertIn("one", ack.stderr)
        self.assertIn("payload unreadable or damaged", ack.stderr)
        inbox = self.cli("inbox", "--owner", "main", code=2)
        self.assertIn("one", inbox.stderr)
        self.assertIn("payload unreadable or damaged", inbox.stderr)
        deep = self.cli("notices", "check", "--deep", code=2)
        self.assertIn("one", deep.stderr)
        self.assertIn("payload unreadable or damaged", deep.stderr)
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT read FROM notices WHERE id='one'").fetchone()[0], 0)
        self.cli("notices", "check")
        self.assertEqual(sw.notice_stats(self.h)[0], 1)

    def test_notice_damage_lists_every_bad_id_and_keeps_rows(self):
        import sqlite3
        for name in ("one", "two", "safe"):
            sw.put_notice(self.h, self.notice(name))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}' WHERE id IN ('one','two')")
        deep = self.cli("notices", "check", "--deep", code=2)
        for name in ("one", "two"):
            self.assertIn(name, deep.stderr)
        self.assertNotIn("safe", deep.stderr)
        ack = self.cli("inbox", "--ack", "--owner", "main", code=2)
        for name in ("one", "two"):
            self.assertIn(name, ack.stderr)
        self.assertNotIn("safe", ack.stderr)
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices WHERE read=1").fetchone()[0], 0)
        self.assertEqual(sw.notice_stats(self.h)[0], 3)
        self.cli("notices", "check")

    def test_notice_damage_read_and_outside_page_rows_are_not_silently_skipped(self):
        import sqlite3
        sw.put_notice(self.h, self.notice("read-damaged", read=True))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}' WHERE id='read-damaged'")
        ack = self.cli("inbox", "--ack", "--owner", "main", code=2)
        self.assertIn("read-damaged", ack.stderr)
        self.assertIn("payload unreadable or damaged", ack.stderr)
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT read FROM notices WHERE id='read-damaged'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0], 1)

        for name in ("one", "two", "three"):
            sw.put_notice(self.h, self.notice(name, owner="cursor"))
        first = sw.notice_page(self.h, "cursor", limit=1, all_=True)
        self.assertEqual(first["notices"][0]["id"], "one")
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}' WHERE id='three'")
        page = self.cli("inbox", "--owner", "cursor", "--cursor", first["cursor"],
                        "--limit", "1", "--all", code=2)
        self.assertIn("three", page.stderr)
        self.assertIn("payload unreadable or damaged", page.stderr)

    def test_notice_damage_keeps_owner_isolation_and_default_owner(self):
        import sqlite3
        sw.put_notice(self.h, self.notice("a1", owner="alice"))
        sw.put_notice(self.h, self.notice("b1", owner="bob"))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}' WHERE id='b1'")
        clean = self.cli("inbox", "--owner", "alice")
        self.assertEqual([row["id"] for row in json.loads(clean.stdout)["notices"]], ["a1"])
        self.cli("inbox", "--owner", "alice", "--ack")
        self.assertEqual(sw.notice_stats(self.h)[1], {"bob": 1})
        damaged = self.cli("inbox", "--owner", "bob", code=2)
        self.assertIn("b1", damaged.stderr)
        self.assertNotIn("a1", damaged.stderr)
        self.env["DSH_SESSION_ID"] = "bob"
        default = self.cli("inbox", "--ack", code=2)
        self.assertIn("b1", default.stderr)
        self.assertEqual(sw.notice_stats(self.h)[1], {"bob": 1})

    def test_notice_deep_check_lists_more_than_twenty_damaged_ids(self):
        import sqlite3
        names = ["bad-" + str(n) for n in range(25)]
        for name in names:
            sw.put_notice(self.h, self.notice(name))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload='{}'")
        deep = self.cli("notices", "check", "--deep", code=2)
        for name in names:
            self.assertIn(name, deep.stderr)
        self.assertNotIn("more damaged notices", deep.stderr)
        self.assertEqual(sw.maintain_notices(self.h)["after"]["total"], 25)

    def test_notice_compressed_payload_damage_is_reported_with_identity(self):
        import gzip
        import sqlite3
        for name in ("packed-bad", "packed-huge"):
            sw.put_notice(self.h, self.notice(name, owner=name))
        bad = gzip.compress(b"x")[:10] + b"garbage"
        huge = gzip.compress(b"x" * (sw.NOTICE_MAX_BYTES + 1))
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            db.execute("UPDATE notices SET payload=NULL,packed=? WHERE id='packed-bad'", (bad,))
            db.execute("UPDATE notices SET payload=NULL,packed=? WHERE id='packed-huge'", (huge,))
        ack = self.cli("inbox", "--ack", "--owner", "packed-bad", code=2)
        self.assertIn("packed-bad", ack.stderr)
        self.assertIn("payload unreadable or damaged", ack.stderr)
        ack = self.cli("inbox", "--ack", "--owner", "packed-huge", code=2)
        self.assertIn("packed-huge", ack.stderr)
        self.assertIn("payload unreadable or damaged", ack.stderr)
        deep = self.cli("notices", "check", "--deep", code=2)
        for name in ("packed-bad", "packed-huge"):
            self.assertIn(name, deep.stderr)
        self.assertIn("payload unreadable or damaged", deep.stderr)
        with sqlite3.connect(str(self.h / "notices/index.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notices WHERE read=1").fetchone()[0], 0)
        self.assertEqual(sw.notice_stats(self.h)[0], 2)

    def test_process_start_fallback_uses_ps_compatible_text(self):
        with patch.object(sw.subprocess, "run", side_effect=PermissionError("ps denied")):
            started = sw.process_started(os.getpid())
        self.assertRegex(started or "", r"^[A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-9][0-9] "
                                        r"[0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4}$")
        self.assertNotIn("start:", started or "")

    def test_notice_schema_commit_before_marker_can_be_reopened(self):
        original = sw.write_atomic
        def fail(path, text):
            if path.name == "store.json":
                raise OSError("injected marker failure")
            return original(path, text)
        with patch.object(sw, "write_atomic", side_effect=fail), self.assertRaises(OSError):
            sw.put_notice(self.h, self.notice("pending"))
        self.assertFalse((self.h / "notices/store.json").exists())
        sw.put_notice(self.h, self.notice("pending"))
        self.assertEqual(sw.notice_page(self.h, "main")["count"], 1)

    def test_notice_pages_bound_large_messages_and_validate_read_flags(self):
        for n in range(4):
            sw.put_notice(self.h, self.notice(str(n), text="x" * 700000))
        page = sw.notice_page(self.h, "main", limit=500, mode="followup")
        self.assertEqual(page["count"], 2)
        self.assertTrue(page["has_more"])
        self.assertLess(len(json.dumps(page).encode()), 2 * 1024 * 1024)
        with self.assertRaises(ValueError):
            sw.put_notice(self.h, dict(self.notice("invalid"), read="false"))
        with self.assertRaises(ValueError):
            sw.maintain_notices(self.h, "compact", owner="")
        self.cli("notices", "compact", "--owner", "", "--bg", code=2)

    def test_legacy_notice_special_files_and_duplicate_ack_fields_are_rejected(self):
        path = sw.notice_path(self.h, "main")
        os.mkfifo(str(path))
        started = time.monotonic()
        with self.assertRaises(ValueError):
            sw.notice_page(self.h, "main")
        self.assertLess(time.monotonic() - started, 2)
        path.unlink()
        path.write_text('{"id":"one","owner":"main","read":false,"read":true}\n')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            sw.notice_page(self.h, "main")
        path.unlink()
        sw.put_notice(self.h, self.notice("valid"))
        for field, value in (("owner", False), ("id", False), ("read", 1)):
            row = self.notice("invalid")
            row[field] = value
            with self.assertRaises(ValueError):
                sw.put_notice(self.h, row)
        self.assertEqual(sw.notice_page(self.h, "main")["unread"], 1)

    def test_notice_failure_keeps_completed_worker_and_never_auto_reexecutes(self):
        path = sw.notice_path(self.h, "main")
        path.write_text("broken\n")
        d = self.add_queue("once", "counter", "--max-attempts", "3")
        self.cli("queue", "tick")
        self.wait_queue_terminal("once")
        self.assertEqual(self.queue_states()["once"], "awaiting_notice")
        self.assertEqual(sw.load_meta(d)["state"], "verified")
        self.assertEqual(sw.load_meta(d)["outcome"], "ok")
        self.assertTrue(sw.pending_notice(d))
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.assertEqual(len(sw.load_meta(d)["rounds"]), 1)
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
        self.cli("notices", "flush", code=1)
        self.cli("prune", "--days", "0", code=2)
        self.assertTrue(d.exists())
        path.unlink()
        self.cli("queue", "tick")
        self.assertFalse(sw.pending_notice(d))
        self.assertEqual(self.queue_states()["once"], "complete")
        self.assertEqual(sw.notice_stats(self.h)[0], 1)
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")

    def test_notice_outbox_survives_commit_before_cleanup_and_does_not_unack(self):
        d, meta = self.job()
        original = Path.unlink
        def interrupt(path, *args, **kwargs):
            if path.parent.name == "outbox":
                raise OSError("crash after notice commit")
            return original(path, *args, **kwargs)
        with patch.object(Path, "unlink", interrupt):
            self.assertFalse(sw.emit_notice(self.h, d, meta))
        notice = sw.notice_page(self.h, "offline")["notices"][0]
        sw.notice_page(self.h, "offline", ack_ids=[notice["id"]])
        self.assertTrue(sw.pending_notice(d))
        self.assertEqual(sw.flush_notices(self.h)["delivered"], 1)
        self.assertFalse(sw.pending_notice(d))
        self.assertEqual(sw.notice_page(self.h, "offline")["unread"], 0)

    def test_notice_outbox_blocks_prune_and_flushes_without_replaying_events(self):
        d, meta = self.job()
        meta.update(state="canceled", outcome="canceled")
        sw.save_meta(d, meta)
        with patch.object(sw, "put_notice", side_effect=OSError("temporarily unavailable")):
            self.assertFalse(sw.emit_notice(self.h, d, meta))
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        with patch.object(sw, "handle_event") as handler:
            self.assertEqual(sw.agent_tick(self.h), 0)
            handler.assert_not_called()
        self.assertFalse(sw.pending_notice(d))
        self.assertEqual(sw.notice_page(self.h, "offline")["unread"], 1)
        sw.notice_page(self.h, "offline", ack=True)
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())

    def test_post_execution_error_requires_inspection_instead_of_budget_retry(self):
        d = self.add_queue("once", "counter", "--max-attempts", "3")
        self.cli("queue", "tick")
        self.wait_queue_terminal("once")
        self.cli("inbox", "--ack")
        meta = sw.load_meta(d)
        meta.update(state="settled", outcome="error", result={"preview": "post execution storage failure"})
        sw.save_meta(d, meta)
        self.assertEqual(self.queue_states()["once"], "uncertain")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")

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

    def test_history_compression_preserves_virtual_cursors_partial_tail_and_consumer(self):
        sw.registry(self.h, "old", {})
        initial = sw.agent_init_offset(self.h)
        for n in range(12):
            sw.registry(self.h, "new", {}, value=n, text="中文")
        first = sw.event_page(self.h, initial, 3)
        active = self.h / "registry.jsonl"
        with active.open("ab") as out:
            out.write(b'{"event":"tail"')
        original = active.read_bytes()
        sw.history_compact(self.h)
        self.assertEqual(active.read_bytes(), original)
        result = sw.history_compact(self.h, apply=True)
        self.assertEqual(result["new_segments"], 1)
        self.assertEqual(active.read_bytes(), b'{"event":"tail"')
        rest = sw.event_page(self.h, first["cursor"])
        self.assertEqual([e["value"] for e in rest["events"]], list(range(3, 12)))
        self.assertEqual(sw.agent_init_offset(self.h), initial)
        with active.open("ab") as out:
            out.write(b'}\n')
        seen = []
        with patch.object(sw, "handle_event", side_effect=lambda h, ev, cfg: seen.append(ev)):
            self.assertEqual(sw.agent_tick(self.h), 13)
            self.assertEqual(sw.agent_tick(self.h), 0)
        self.assertEqual(len(seen), 13)
        self.assertEqual(seen[-1]["event"], "tail")

    def test_history_rotation_recovers_both_sides_of_active_file_switch(self):
        for phase in ("before_replace", "after_replace"):
            with self.subTest(phase=phase):
                h = self.base / phase
                h.mkdir(); (h / "jobs").mkdir(); (h / "notices").mkdir()
                sw.registry(h, "one", {})
                original_replace, original_write = sw.os.replace, sw.write_atomic

                def replace(source, target):
                    if phase == "before_replace" and Path(target) == h / "registry.jsonl":
                        raise OSError("injected before replace")
                    return original_replace(source, target)

                def write(path, value):
                    if phase == "after_replace" and Path(path) == h / "history/layout.json" and (h / "history/rotation.json").exists():
                        raise OSError("injected after replace")
                    return original_write(path, value)

                with patch.object(sw.os, "replace", side_effect=replace), patch.object(sw, "write_atomic", side_effect=write), self.assertRaises(OSError):
                    sw.history_compact(h, apply=True)
                self.assertTrue((h / "history/rotation.json").exists())
                sw.registry(h, "two", {})
                self.assertEqual([e["event"] for e in sw.event_page(h)["events"]], ["one", "two"])
                self.assertFalse((h / "history/rotation.json").exists())

    def test_history_concurrent_append_rotate_and_read_never_loses_events(self):
        sw.agent_init_offset(self.h)
        def work(n):
            sw.registry(self.h, "record", {}, value=n)
            if n % 4 == 0:
                try:
                    sw.history_compact(self.h, apply=True)
                except BlockingIOError:
                    pass
            return n
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(work, range(40)))
        seen, cursor = [], 0
        while True:
            page = sw.event_page(self.h, cursor, 7)
            seen.extend(e["value"] for e in page["events"])
            cursor = page["cursor"]
            if not page["has_more"]:
                break
        self.assertEqual(sorted(seen), list(range(40)))
        with patch.object(sw, "handle_event") as handler:
            self.assertEqual(sw.agent_tick(self.h), 40)
            self.assertEqual(handler.call_count, 40)

    def test_history_corruption_stops_consumption_without_replay(self):
        sw.agent_init_offset(self.h)
        sw.registry(self.h, "first", {})
        sw.history_compact(self.h, apply=True)
        segment = next((self.h / "history").glob("*.gz"))
        original = segment.read_bytes()
        segment.write_bytes(original[:-5])
        with self.assertRaises(ValueError):
            sw.event_page(self.h)
        with self.assertRaises(ValueError):
            sw.agent_tick(self.h)
        self.assertEqual(sw.agent_init_offset(self.h), 0)
        segment.write_bytes(original)
        with patch.object(sw, "handle_event"):
            self.assertEqual(sw.agent_tick(self.h), 1)
        committed = sw.agent_init_offset(self.h)
        sw.registry(self.h, "second", {})
        active = self.h / "registry.jsonl"
        active.write_bytes(b'{"event":"rewritten event with enough padding"}\n' * 10)
        with self.assertRaises(ValueError):
            sw.agent_tick(self.h)
        self.assertEqual(sw.agent_init_offset(self.h), committed)

    def test_history_prune_requires_consumption_and_preserves_records_and_unread(self):
        d, meta = self.job()
        meta.update(state="canceled", outcome="canceled")
        sw.save_meta(d, meta)
        sw.agent_init_offset(self.h)
        for n in range(3):
            sw.registry(self.h, "history-test", meta if n == 0 else {}, value=n)
            sw.history_compact(self.h, apply=True)
        self.assertEqual(sw.history_compact(self.h, apply=True, prune=True, keep=1, days=0)["pruned"], [])
        with patch.object(sw, "handle_event"):
            self.assertEqual(sw.agent_tick(self.h), 3)
        self.assertEqual(sw.history_compact(self.h, apply=True, prune=True, keep=1, days=0)["protected"], [d.name])
        sw.emit_notice(self.h, d, meta)
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.cli("inbox", "--owner", "offline", "--ack")
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())
        result = sw.history_compact(self.h, apply=True, prune=True, keep=1, days=0)
        self.assertEqual(len(result["pruned"]), 2)
        with self.assertRaisesRegex(ValueError, "expired"):
            sw.event_page(self.h, 0)
        status = sw.history_status(self.h)
        self.assertEqual(sw.event_page(self.h, status["first_cursor"])["events"][0]["value"], 2)
        with patch.object(sw, "handle_event"):
            self.assertEqual(sw.agent_tick(self.h), 0)

    def test_history_initial_partial_event_is_skipped_after_rotation(self):
        active = self.h / "registry.jsonl"
        active.write_bytes(b'{"event":"historical')
        sw.agent_init_offset(self.h)
        with active.open("ab") as out:
            out.write(b'"}\n{"event":"new"}\n')
        sw.history_compact(self.h, apply=True)
        with patch.object(sw, "handle_event") as handler:
            self.assertEqual(sw.agent_tick(self.h), 1)
            self.assertEqual(handler.call_args.args[1]["event"], "new")
        self.assertFalse((self.h / "agent.partial").exists())

    def test_history_segment_and_page_sizes_remain_bounded(self):
        active = self.h / "registry.jsonl"
        active.write_bytes(b"".join((json.dumps({"n": n, "text": "x" * 160000}) + "\n").encode() for n in range(60)))
        sw.history_compact(self.h, apply=True)
        status = sw.history_status(self.h)
        self.assertEqual(status["segments"], 2)
        page = sw.event_page(self.h, 0, 500)
        self.assertTrue(page["has_more"])
        self.assertLess(len(page["events"]), 60)
        self.assertGreater(page["cursor"], 0)

    def test_history_prune_preview_matches_apply_without_changing_events(self):
        for n in range(3):
            sw.registry(self.h, "preview", {}, value=n)
            sw.history_compact(self.h, apply=True)
        sw.agent_init_offset(self.h)
        directory = self.h / "history"
        before = {p.name: p.read_bytes() for p in directory.glob("*.gz")}
        layout = (directory / "layout.json").read_bytes()
        preview = sw.history_compact(self.h, prune=True, keep=1, days=0)
        self.assertEqual(len(preview["pruned"]), 2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.glob("*.gz")})
        self.assertEqual(layout, (directory / "layout.json").read_bytes())
        applied = sw.history_compact(self.h, apply=True, prune=True, keep=1, days=0)
        self.assertEqual(preview["pruned"], applied["pruned"])

    def test_prune_keeps_newest_and_rejects_corrupt_unconfirmed_notices(self):
        for name, date in (("old", "2000-01-01T00:00:00Z"), ("new", "2001-01-01T00:00:00Z")):
            d = self.h / "jobs" / name
            d.mkdir()
            sw.save_meta(d, {"job": name, "owner": "offline", "state": "canceled", "rounds": [], "settled": date})
        path = sw.notice_path(self.h, "offline")
        path.write_text('{"job":"old","read":false}\nbroken\n')
        self.cli("prune", "--days", "0", code=2)
        self.assertTrue((self.h / "jobs/old").exists())
        path.unlink()
        self.cli("prune", "--days", "0", "--keep", "1")
        self.assertFalse((self.h / "jobs/old").exists())
        self.assertTrue((self.h / "jobs/new").exists())

    def test_prune_retains_terminal_record_with_a_live_execution_pid(self):
        d, meta = self.job()
        meta.update(state="canceled", pid=os.getpid())
        sw.save_meta(d, meta)
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        meta["pid"] = None
        sw.save_meta(d, meta)
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())

    def test_history_background_compaction_and_invalid_event_quarantine(self):
        sw.agent_init_offset(self.h)
        (self.h / "registry.jsonl").write_bytes(b'broken\n{"event":"new"}\n')
        with patch.object(sw, "handle_event"):
            self.assertEqual(sw.agent_tick(self.h), 1)
            self.assertEqual(sw.agent_tick(self.h), 0)
        invalid = list(sw.strict_jsonl(self.h / "history/invalid.jsonl"))
        self.assertEqual(len(invalid), 1)
        self.assertEqual(bytes.fromhex(invalid[0]["raw_hex"]), b"broken\n")
        result = json.loads(self.cli("history", "compact", "--apply", "--bg").stdout)
        output = Path(result["file"])
        self.wait_for(output.exists)
        self.assertTrue(json.loads(output.read_text())["applied"])
        self.assertEqual(sw.history_status(self.h)["active_bytes"], 0)
        with self.assertRaisesRegex(ValueError, "invalid event"):
            sw.event_page(self.h)
        (self.h / "history/layout.json").write_text('{"v":2}')
        failed = json.loads(self.cli("history", "compact", "--apply", "--bg").stdout)
        self.wait_for(Path(failed["file"]).exists)
        self.assertEqual(json.loads(Path(failed["file"]).read_text())["state"], "error")

    def test_invalid_rotation_layout_never_replaces_active_data(self):
        sw.registry(self.h, "original", {})
        active = self.h / "registry.jsonl"
        original = active.read_bytes()
        directory = self.h / "history"
        stage = directory / ("active-" + "a" * 32 + ".jsonl")
        stage.write_bytes(b"")
        journal = {"stage": stage.name, "old_sha256": sw.content_sha(active), "new_sha256": sw.content_sha(stage),
                   "layout": {"v": 1, "first": 0, "active_base": 10, "segments": []}}
        (directory / "rotation.json").write_text(json.dumps(journal))
        with self.assertRaises(ValueError):
            sw.event_page(self.h)
        self.assertEqual(active.read_bytes(), original)
        self.assertTrue(stage.exists())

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

    def add_queue(self, job, task="ok", *args):
        self.cli("queue", "add", task, "--job", job, "--verify", "true", "--cwd", str(self.cwd), "--agent", "dsh", *args)
        return self.h / "jobs" / job

    def queue_states(self):
        return {task["job"]: task["state"] for task in json.loads(self.cli("queue", "status").stdout)["tasks"]}

    def wait_queue_terminal(self, job):
        self.wait_for(lambda: self.queue_states()[job] not in ("ready", "admitted", "running", "verifying", "reviewing", "settling", "waiting", "canceling"))

    def import_queue(self, document, code=0):
        path = self.base / "task-contract.json"
        path.write_text(json.dumps(document))
        return self.cli("queue", "import", "--file", str(path), code=code)

    def test_queue_priority_dag_and_readable_contract_export(self):
        self.import_queue({"id": "flow", "defaults": {"cwd": str(self.cwd), "verify": "true", "agent": "dsh"},
                           "tasks": [{"id": "low", "task": "ok", "priority": "P3"},
                                     {"id": "second", "task": "queue-b", "deps": ["first"]},
                                     {"id": "first", "task": "queue-a", "priority": "P0"}]})
        self.assertFalse((self.cwd / "a.txt").exists())
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], ["first"])
        self.wait_queue_terminal("first")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], ["second"])
        self.wait_queue_terminal("second")
        self.assertEqual((self.cwd / "b.txt").read_text(), "B")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], ["low"])
        self.wait_queue_terminal("low")
        report = json.loads(self.cli("queue", "export").stdout)
        self.assertIn("Dependencies: first", Path(report["file"]).read_text())

    def test_dependency_receipts_expire_before_admission(self):
        d = self.add_queue("parent", "queue-a")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        self.add_queue("child", "queue-b", "--depends-on", "parent")
        (self.cwd / "a.txt").write_text("edited")
        self.assertEqual(self.queue_states()["child"], "awaiting_verification")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        (self.cwd / "a.txt").write_text("A")
        self.cli("verify", "parent")
        self.cli("queue", "tick")
        self.wait_queue_terminal("child")
        self.assertEqual((self.cwd / "b.txt").read_text(), "B")

    def test_stale_review_cannot_confirm_or_integrate_reverified_code(self):
        d = self.start("edit", "--isolate", "copy", "--verify", "true")
        self.cli("review", d.name)
        meta = sw.load_meta(d)
        (Path(meta["cwd"]) / "code.py").write_text("value = 3\n")
        self.cli("verify", d.name)
        self.cli("confirm", d.name, code=2)
        self.cli("apply", d.name, "--apply", code=2)
        self.cli("review", d.name)
        self.cli("confirm", d.name)

    def test_origin_receipt_expires_and_can_be_refreshed_without_copy(self):
        self.add_queue("parent", "edit", "--isolate", "copy")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        self.cli("apply", "parent", "--apply", "--verify-origin")
        self.add_queue("child", "ok", "--depends-on", "parent")
        (self.cwd / "unrelated.txt").write_text("later edit")
        self.assertEqual(self.queue_states()["child"], "awaiting_integration")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.cli("apply", "parent", "--apply", "--verify-origin")
        self.cli("queue", "tick")
        self.wait_queue_terminal("child")
        self.assertEqual((self.cwd / "unrelated.txt").read_text(), "later edit")

    def test_dependency_is_rechecked_after_admission_before_worker_exec(self):
        self.add_queue("parent", "queue-a")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        d = self.add_queue("child", "queue-b", "--depends-on", "parent", "--isolate", "copy", "--delivery-only")
        original = sw.spawn_round

        def hold(args, h, directory, meta, task, kind, _locked=False):
            (self.cwd / "a.txt").write_text("changed after admission")
            original(args, h, directory, meta, task, kind, _locked=_locked)

        with patch.object(sw, "spawn_round", side_effect=hold), patch.dict(os.environ, self.env):
            sw.queue_tick(self.h)
        self.wait_for(lambda: sw.load_meta(d)["queue"]["admission"] == "held")
        self.assertFalse((d / "r1/execution.json").exists())
        self.assertEqual(sw.load_meta(d)["queue"]["attempts"], 0)
        (self.cwd / "a.txt").write_text("A")
        self.cli("verify", "parent")
        self.wait_for(lambda: not sw.job_alive(sw.load_meta(d).get("watcher_pid")))
        self.cli("queue", "tick")
        self.wait_queue_terminal("child")
        meta = sw.load_meta(d)
        self.assertEqual(meta["queue"]["attempts"], 1)
        self.assertEqual(meta["isolation"]["state"], "ready")
        self.assertEqual((Path(meta["cwd"]) / "b.txt").read_text(), "B")

    def test_queue_rejects_bad_dag_before_writing_jobs(self):
        base = {"cwd": str(self.cwd), "verify": "true"}
        for tasks in ([{"id": "a", "task": "ok", "deps": ["missing"]}],
                      [{"id": "a", "task": "ok", "deps": ["b"]}, {"id": "b", "task": "ok", "deps": ["a"]}],
                      [{"id": "a", "task": "ok"}, {"id": "a", "task": "other"}]):
            self.import_queue({"id": "bad", "defaults": base, "tasks": tasks}, code=2)
            self.assertEqual(list((self.h / "jobs").iterdir()), [])
        self.import_queue({"id": "bad", "defaults": base,
                           "tasks": [{"id": "a", "task": "ok"}, {"id": "b", "task": "ok", "timeout": -1}]}, code=2)
        self.assertEqual(list((self.h / "jobs").iterdir()), [])
        self.import_queue({"id": "bad-engine", "defaults": base,
                           "tasks": [{"id": "a", "task": "ok"},
                                     {"id": "b", "task": "ok", "agent": "dsh", "provider": "codex"}]}, code=2)
        self.assertEqual(list((self.h / "jobs").iterdir()), [])

    def test_queue_batch_replay_conflict_and_partial_import_recovery(self):
        tasks = [sw.queue_task({"job": job, "task": "ok", "verify": "true"}, self.cwd) for job in ("a", "b")]
        original = sw._prepare_job
        calls = []

        def interrupt(args, h):
            if calls:
                raise OSError("injected partial import")
            calls.append(args.job)
            return original(args, h)

        with patch.object(sw, "_prepare_job", side_effect=interrupt), self.assertRaises(OSError):
            sw.queue_import(self.h, "batch", tasks)
        self.assertEqual(self.queue_states()["a"], "import_pending")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.cli("queue", "recover-import", "batch")
        self.assertEqual(self.queue_states(), {"a": "ready", "b": "ready"})
        self.assertTrue(sw.queue_import(self.h, "batch", tasks)["replayed"])
        changed = copy.deepcopy(tasks)
        changed[0]["task"] = "different"
        with self.assertRaises(ValueError):
            sw.queue_import(self.h, "batch", changed)

    def test_queue_two_ticks_respect_capacity_and_gate_duration(self):
        self.add_queue("one", "slow-counter")
        self.add_queue("two", "slow-counter")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli("queue", "tick"), range(2)))
        self.assertEqual(sum(len(json.loads(r.stdout)["started"]) for r in results), 1)
        self.wait_queue_terminal("one")
        self.cli("queue", "tick")
        self.wait_queue_terminal("two")
        self.assertEqual((self.cwd / "runs.txt").read_text(), "2")

    def test_queue_import_recovers_crash_after_initial_metadata(self):
        tasks = [sw.queue_task({"job": "partial", "task": "queue-a", "verify": "test -s a.txt"}, self.cwd)]
        original = sw.save_meta

        def interrupt(d, meta):
            original(d, meta)
            raise OSError("crash after first metadata")

        with patch.object(sw, "save_meta", side_effect=interrupt), self.assertRaises(OSError):
            sw.queue_import(self.h, "initial-write", tasks)
        d = self.h / "jobs/partial"
        self.assertFalse((d / "task.md").exists())
        self.cli("queue", "recover-import", "initial-write")
        self.assertEqual((d / "task.md").read_text().strip(), "queue-a")
        self.assertEqual((d / "verify.txt").read_text().strip(), "test -s a.txt")
        self.cli("queue", "tick")
        self.wait_queue_terminal("partial")
        self.assertEqual(self.queue_states()["partial"], "complete")

    def test_queue_review_refuses_unknown_verification_marker(self):
        d = self.add_queue("one")
        self.cli("queue", "tick")
        self.wait_queue_terminal("one")
        meta = sw.load_meta(d)
        meta["verification_pid"] = 99999999
        sw.save_meta(d, meta)
        self.cli("review", "one", "--ack-uncertain", code=2)
        self.cli("confirm", "one", code=2)
        self.cli("verify", "one", "--check", code=1)
        self.assertEqual(self.queue_states()["one"], "uncertain")

    def test_queue_uncertain_admission_is_not_replayed_even_with_retry_budget(self):
        d = self.add_queue("uncertain", "counter", "--max-attempts", "3")
        with patch.object(sw, "spawn_round", side_effect=RuntimeError("crash after admission")), self.assertRaises(RuntimeError):
            sw.queue_tick(self.h)
        self.assertEqual(self.queue_states()["uncertain"], "uncertain")
        self.cli("queue", "tick")
        self.assertFalse((self.cwd / "runs.txt").exists())
        self.cli("queue", "retry", "uncertain", code=2)
        self.cli("queue", "retry", "uncertain", "--ack-uncertain")
        self.cli("queue", "tick")
        self.wait_queue_terminal("uncertain")
        self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
        self.assertEqual(sw.load_meta(d)["queue"]["attempts"], 2)

    def test_queue_failure_blocks_children_and_manual_continue_reenters_queue(self):
        self.add_queue("a", "queue-fail")
        self.add_queue("b", "queue-b", "--depends-on", "a")
        self.cli("queue", "tick")
        self.wait_queue_terminal("a")
        self.assertEqual(self.queue_states()["b"], "blocked_failure")
        self.cli("queue", "tick")
        self.assertFalse((self.cwd / "b.txt").exists())
        self.cli("continue", "a", "queue-a")
        self.assertEqual(len(sw.load_meta(self.h / "jobs/a")["rounds"]), 1)
        self.assertEqual(self.queue_states()["a"], "ready")
        self.cli("queue", "tick")
        self.wait_queue_terminal("a")
        self.cli("queue", "tick")
        self.wait_queue_terminal("b")
        self.assertEqual((self.cwd / "b.txt").read_text(), "B")

    def test_queue_confirmation_review_and_integration_gate_dependencies(self):
        d = self.add_queue("parent", "edit", "--isolate", "copy", "--require-confirmation", "--require-review")
        self.add_queue("child", "ok", "--depends-on", "parent")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        self.assertEqual(sw.load_meta(d)["review"]["verdict"], "pass")
        self.assertEqual(self.queue_states()["parent"], "awaiting_confirmation")
        self.cli("confirm", "parent")
        self.assertEqual(self.queue_states()["child"], "awaiting_integration")
        self.cli("queue", "tick")
        self.assertEqual(sw.load_meta(self.h / "jobs/child")["rounds"], [])
        self.cli("apply", "parent", "--apply", "--verify-origin")
        self.cli("queue", "tick")
        self.wait_queue_terminal("child")

    def test_queue_stop_and_resume_keep_active_worker_and_do_not_repeat(self):
        self.add_queue("one", "slow-counter")
        self.add_queue("two", "counter", "--depends-on", "one")
        control = None
        try:
            control = json.loads(self.cli("queue", "start").stdout)
            self.wait_for(lambda: (self.cwd / "slow.ready").exists())
            self.cli("queue", "stop")
            self.wait_queue_terminal("one")
            self.assertEqual(self.queue_states()["two"], "ready")
            self.cli("queue", "tick")
            self.assertEqual((self.cwd / "runs.txt").read_text(), "1")
            control = json.loads(self.cli("queue", "start").stdout)
            self.wait_queue_terminal("two")
            self.assertEqual((self.cwd / "runs.txt").read_text(), "2")
        finally:
            self.cli("queue", "stop")

    def test_queue_auto_retry_limit_and_no_pipeline_bypass(self):
        self.add_queue("retry", "counter", "--max-attempts", "2")
        d = self.h / "jobs/retry"
        meta = sw.load_meta(d)
        meta["verify_cmd"] = "test $(cat runs.txt) -eq 2"
        sw.save_meta(d, meta)
        self.cli("queue", "tick")
        self.wait_queue_terminal("retry")
        with patch.object(sw, "cmd_continue") as continuation:
            self.assertFalse(sw._continue_job(self.h, "retry", "wrong", "verify_fail"))
            continuation.assert_not_called()
        self.cli("queue", "tick")
        self.wait_queue_terminal("retry")
        self.assertEqual(self.queue_states()["retry"], "complete")
        self.assertEqual(sw.load_meta(d)["queue"]["attempts"], 2)
        self.assertIn("上一轮验收反馈", (d / "r2/task.md").read_text())
        self.assertIn("test $(cat runs.txt) -eq 2", (d / "r2/task.md").read_text())
        self.assertIn("[SW 验收契约]", (d / "r1/task.md").read_text())

    def test_queue_scheduler_crash_restart_observes_existing_worker(self):
        self.add_queue("one", "slow-counter")
        self.add_queue("two", "counter", "--depends-on", "one")
        try:
            control = json.loads(self.cli("queue", "start").stdout)
            self.wait_for(lambda: (self.cwd / "slow.ready").exists())
            os.kill(control["runner"]["pid"], signal.SIGKILL)
            self.wait_for(lambda: not sw.job_alive(control["runner"]["pid"]))
            self.cli("queue", "start")
            self.wait_queue_terminal("two")
            self.assertEqual((self.cwd / "runs.txt").read_text(), "2")
            self.assertEqual(len(sw.load_meta(self.h / "jobs/one")["rounds"]), 1)
        finally:
            self.cli("queue", "stop")

    def test_queue_old_launcher_cannot_bypass_pending_retry_admission(self):
        d = self.add_queue("pending")
        meta = sw.load_meta(d)
        meta["rounds"] = [{"n": 1}]
        sw.save_meta(d, meta)
        self.cli("_run", "--job", "pending", "--round", "1", code=1)
        self.assertEqual(sw.load_meta(d)["state"], "queued")
        self.assertFalse((d / "r1").exists())

    def test_queue_cancel_during_gate_stops_process_and_releases_capacity(self):
        script = self.cwd / "gate.py"
        script.write_text("from pathlib import Path\nimport time\nPath('gate.ready').write_text('ready')\ntime.sleep(120)\n")
        d = self.add_queue("gate")
        meta = sw.load_meta(d)
        meta["verify_cmd"] = shlex.quote(sys.executable) + " gate.py"
        sw.save_meta(d, meta)
        self.add_queue("next", "counter")
        self.cli("queue", "tick")
        self.wait_for(lambda: (self.cwd / "gate.ready").exists())
        self.assertEqual(self.queue_states()["gate"], "verifying")
        start = time.monotonic()
        self.cli("cancel", "gate")
        self.wait_queue_terminal("gate")
        self.assertLess(time.monotonic() - start, 8)
        self.assertEqual(self.queue_states()["gate"], "canceled")
        self.assertEqual(sw.load_json(d / "verdict.json")["exit"], 130)
        self.cli("queue", "tick")
        self.wait_queue_terminal("next")

    def test_queue_origin_gate_can_be_rechecked_without_reapplying(self):
        d = self.add_queue("parent", "edit", "--isolate", "copy")
        meta = sw.load_meta(d)
        meta["verify_cmd"] = "test -f code.py && test ! -e forbid"
        sw.save_meta(d, meta)
        self.add_queue("child", "ok", "--depends-on", "parent")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        (self.cwd / "forbid").write_text("temporary environment failure")
        self.cli("apply", "parent", "--apply", "--verify-origin", code=1)
        self.assertEqual(self.queue_states()["child"], "awaiting_integration")
        (self.cwd / "forbid").unlink()
        self.cli("apply", "parent", "--apply", "--verify-origin")
        self.cli("queue", "tick")
        self.wait_queue_terminal("child")

    def test_queue_capacity_two_counts_same_directory_waiters(self):
        self.add_queue("one", "slow-counter")
        self.add_queue("two", "slow-counter")
        self.add_queue("three", "counter")
        self.assertEqual(json.loads(self.cli("queue", "tick", "--max-active", "2").stdout)["started"], ["one", "two"])
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.wait_queue_terminal("one")
        self.wait_queue_terminal("two")
        self.cli("queue", "tick")
        self.wait_queue_terminal("three")
        self.assertEqual((self.cwd / "runs.txt").read_text(), "3")

    def test_prune_keeps_dependency_records_needed_by_queued_tasks(self):
        self.add_queue("a")
        self.add_queue("b", "ok", "--depends-on", "a")
        self.cli("queue", "tick")
        self.wait_queue_terminal("a")
        self.cli("inbox", "--ack")
        self.cli("prune", "--days", "0")
        self.assertTrue((self.h / "jobs/a").exists())

    def test_queue_unknown_quality_action_reserves_slot_and_checks_process(self):
        d = self.add_queue("unknown")
        self.add_queue("next", "counter")
        meta = sw.load_meta(d)
        meta.update(state="verified", outcome="ok", rounds=[{"n": 1}], verification_pid=99999999,
                    verdict={"verdict": "pass"})
        meta["queue"].update(admission="admitted", attempts=1)
        sw.save_meta(d, meta)
        log = d / "verify-logs"
        log.mkdir()
        (log / "process.json").write_text(json.dumps({"pid": os.getpid(), "process_started": sw.process_started(os.getpid()), "state": "running"}))
        self.assertEqual(self.queue_states()["unknown"], "uncertain")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.cli("queue", "retry", "unknown", "--ack-uncertain", code=2)
        (log / "process.json").write_text('{"state":"exited"}')
        self.cli("queue", "retry", "unknown", "--ack-uncertain")
        self.assertEqual(self.queue_states()["unknown"], "ready")

    def test_queue_manual_completion_actions_obey_capacity(self):
        self.add_queue("old")
        self.cli("queue", "tick")
        self.wait_queue_terminal("old")
        self.add_queue("active", "slow-counter")
        self.cli("queue", "tick")
        self.wait_for(lambda: (self.cwd / "slow.ready").exists())
        self.cli("review", "old", code=2)
        self.cli("verify", "old", code=2)
        self.wait_queue_terminal("active")
        self.cli("verify", "old")
        self.cli("review", "old")

    def test_queue_cancel_during_review_stops_capture(self):
        (self.cwd / "review.delay").write_text("delay")
        d = self.add_queue("review", "ok", "--require-review")
        self.cli("queue", "tick")
        self.wait_for(lambda: (self.cwd / "review.ready").exists())
        logs = Path(sw.load_meta(d)["review_pending"]["logs"])
        self.wait_for(lambda: (logs / "execution.json").exists())
        pid = sw.load_json(logs / "execution.json")["pid"]
        self.cli("cancel", "review")
        self.wait_queue_terminal("review")
        self.assertFalse(sw.job_alive(pid))
        self.assertEqual(self.queue_states()["review"], "canceled")

    def test_queue_partial_import_recovery_rejects_changed_defaults(self):
        tasks = [sw.queue_task({"job": name, "task": "ok", "verify": "true"}, self.cwd) for name in ("a", "b")]
        original = sw._prepare_job
        calls = []

        def interrupt(args, h):
            if calls:
                raise OSError("injected partial import")
            calls.append(args.job)
            return original(args, h)

        with patch.object(sw, "_prepare_job", side_effect=interrupt), self.assertRaises(OSError):
            sw.queue_import(self.h, "partial", tasks)
        sw.update_config(self.h, "worker.provider", "qwen")
        self.cli("queue", "recover-import", "partial", code=2)
        self.assertFalse((self.h / "jobs/b").exists())

    def test_structured_worker_report_cannot_override_process_exit(self):
        d = self.start("report-fail", "--verify", "true", code=1)
        result = json.loads(self.cli("result", "get", d.name).stdout)
        self.assertEqual(result["report"]["report"]["items"][0]["status"], "passed")
        self.assertEqual(result["execution"]["exit"], 7)
        self.assertEqual(result["execution"]["source"], "worker_process")
        self.assertEqual(result["execution"]["outcome"], "failed")
        self.assertEqual(sw.load_meta(d)["state"], "settled")
        self.assertEqual(result["verification"]["exit"], 0)
        self.cli("verify", d.name, "--check", code=1)

    def test_post_exit_supervisor_failure_keeps_observed_exit(self):
        args = types.SimpleNamespace(home=str(self.h), task="report-ok", job="test-job", cwd=str(self.cwd),
                                     agent="dsh", verify="true", owner="offline", target=None, expect=[], timeout=0, quiet=True)
        with patch.dict(os.environ, self.env), patch.object(sw, "submit_report", side_effect=RuntimeError("post-exit failure")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sw.cmd_run(args), 1)
        d = self.h / "jobs/test-job"
        meta = sw.load_meta(d)
        self.assertEqual(meta["outcome"], "error")
        self.assertEqual(meta["rounds"][0]["exit"], 0)
        self.assertEqual(json.loads(self.cli("result", "get", d.name).stdout)["execution"]["exit"], 0)

    def test_linked_work_holds_capacity_and_prevents_duplicate_admission(self):
        d = self.add_queue("one", "ok", "--max-attempts", "3")
        self.cli("queue", "tick")
        self.wait_queue_terminal("one")
        self.attach_link(d)
        self.write_evidence()
        self.add_queue("two", "counter")
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.assertEqual(self.queue_states()["one"], "awaiting_jobs")
        self.write_evidence(state="exited", exit=0)
        self.cli("verify", d.name)
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], ["two"])
        self.wait_queue_terminal("two")

    def test_report_validation_replay_conflict_and_stale_round(self):
        d = self.start("report-ok", "--verify", "true")
        path = self.base / "report.json"
        report = sw.load_json(d / "r1/report.json")["report"]
        path.write_text(json.dumps(report, sort_keys=True))
        self.assertTrue(json.loads(self.cli("result", "submit", d.name, "--round", "1", "--file", str(path)).stdout)["replayed"])
        report["summary"] = "different"
        path.write_text(json.dumps(report))
        self.cli("result", "submit", d.name, "--round", "1", "--file", str(path), code=2)
        self.cli("continue", d.name, "ok")
        self.cli("wait", d.name, "--timeout", "10")
        self.cli("result", "submit", d.name, "--round", "1", "--file", str(path), code=2)
        self.assertIsNone(json.loads(self.cli("result", "get", d.name).stdout)["report"])
        self.assertEqual(json.loads(self.cli("result", "get", d.name, "--round", "1").stdout)["execution"]["exit"], 0)
        self.assertEqual(json.loads(self.cli("result", "get", d.name, "--round", "1").stdout)["verification"]["verdict"], "pass")

    def test_invalid_worker_report_is_retained_without_changing_outcome(self):
        d = self.start("report-invalid", "--verify", "true")
        result = json.loads(self.cli("result", "get", d.name).stdout)
        self.assertIsNone(result["report"])
        self.assertIn("fields", result["report_error"]["error"])
        self.assertEqual(result["execution"]["exit"], 0)
        self.assertEqual(sw.load_meta(d)["state"], "verified")

    def test_new_report_cannot_attach_to_an_old_unreported_round(self):
        d = self.start("ok", "--verify", "true")
        self.cli("continue", d.name, "ok")
        self.cli("wait", d.name, "--timeout", "10")
        file = self.base / "report.json"
        file.write_text('{"v":1,"summary":"current round"}')
        self.cli("result", "submit", d.name, "--round", "1", "--file", str(file), code=2)
        self.cli("result", "submit", d.name, "--round", "2", "--file", str(file))
        self.assertIsNone(json.loads(self.cli("result", "get", d.name, "--round", "1").stdout)["report"])

    def test_report_schema_and_input_bounds(self):
        for value in ({"v": True, "summary": "x"}, {"v": 1, "summary": ""},
                      {"v": 1, "summary": "x", "execution": {"exit": 0}},
                      {"v": 1, "summary": "x", "inputs": {"n": float("inf")}},
                      {"v": 1, "summary": "x", "items": [{"name": "x", "status": "success"}]},
                      {"v": 1, "summary": "x", "thresholds": [{"name": "x", "met": 1}]},
                      {"v": 1, "summary": "x", "anomalies": ["a" * 1000] * 20}):
            with self.subTest(value=str(value)[:80]), self.assertRaises(ValueError):
                sw.result_report(value)
        path = self.base / "input.json"
        for raw in ('{"v":1,"v":1,"summary":"x"}', '{"v":1,"summary":"x","inputs":{"n":NaN}}'):
            path.write_text(raw)
            with self.assertRaises(ValueError):
                sw.bounded_json(path, 8192)
        path.write_text("x" * 8193)
        with self.assertRaises(ValueError):
            sw.bounded_json(path, 8192)

    def test_concurrent_reports_accept_one_and_keep_actual_execution_missing(self):
        d, meta = self.job()
        (d / "r1").mkdir()
        files = []
        for i in range(2):
            file = self.base / f"report-{i}.json"
            file.write_text(json.dumps({"v": 1, "summary": str(i)}))
            files.append(file)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda p: subprocess.run([sys.executable, str(CLI), "result", "submit", d.name,
                "--round", "1", "--file", str(p)], env=self.env, capture_output=True, timeout=10), files))
        self.assertEqual(sorted(p.returncode for p in results), [0, 2])
        self.assertEqual(json.loads(self.cli("result", "get", d.name).stdout)["execution"]["source"], "missing")

    def attach_link(self, d, identity="external", **extra):
        file = self.base / "link.json"
        file.write_text(json.dumps({"id": identity, "location": "local", "evidence_path": "external.json", **extra}))
        return self.cli("jobs", "attach", d.name, "--round", "1", "--file", str(file))

    def write_evidence(self, **extra):
        value = {"v": 1, "id": "external", "state": "running", "updated_at": sw.now(), **extra}
        (self.cwd / "external.json").write_text(json.dumps(value))

    def observe_link(self, d):
        return json.loads(self.cli("jobs", "status", d.name).stdout)["jobs"][0]

    def test_linked_jobs_observe_evidence_not_pid_or_exit_claims(self):
        d, _ = self.job()
        self.attach_link(d, expected_artifacts=["result"])
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        self.write_evidence()
        self.assertEqual(self.observe_link(d)["state"], "running")
        self.write_evidence(state="exited")
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        self.write_evidence(state="exited", exit=0, artifacts=[{"name": "result", "path": "output.txt"}])
        self.assertEqual(self.observe_link(d)["state"], "incomplete")
        (self.cwd / "output.txt").write_text("data")
        self.assertEqual(self.observe_link(d)["state"], "complete")
        self.write_evidence(state="exited", exit=3)
        self.assertEqual(self.observe_link(d)["state"], "failed")
        self.assertEqual(sw.load_meta(d)["state"], "settled")

    def test_link_evidence_identity_staleness_future_and_remote(self):
        d, _ = self.job()
        self.attach_link(d)
        self.write_evidence(id="different", state="exited", exit=0)
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        self.write_evidence(updated_at="2000-01-01T00:00:00Z")
        self.assertEqual(self.observe_link(d)["state"], "stale")
        self.write_evidence(updated_at="2099-01-01T00:00:00Z")
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        self.attach_link(d, identity="remote", location="remote-host", pid=os.getpid())
        observed = json.loads(self.cli("jobs", "status", d.name).stdout)["jobs"][1]
        self.assertIsNone(observed["pid_alive"])
        self.assertEqual(observed["state"], "unknown")

    def test_link_evidence_paths_fifo_and_hung_reads_are_bounded(self):
        d, meta = self.job()
        outside = self.base / "outside.json"
        outside.write_text(json.dumps({"v": 1, "id": "external", "state": "exited", "exit": 0, "updated_at": sw.now()}))
        (self.cwd / "external.json").symlink_to(outside)
        self.attach_link(d)
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        (self.cwd / "external.json").unlink()
        os.mkfifo(str(self.cwd / "external.json"))
        start = time.monotonic()
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        self.assertLess(time.monotonic() - start, 3)
        with patch.object(sw.subprocess, "run", side_effect=subprocess.TimeoutExpired("reader", 1)):
            self.assertIn("timed out", sw.observe_links(self.h, d, meta)[0]["problem"])

    def test_link_pid_identity_is_not_process_takeover(self):
        d, meta = self.job()
        self.attach_link(d, pid=os.getpid())
        self.write_evidence()
        self.assertEqual(self.observe_link(d)["state"], "running")
        self.write_evidence(state="exited", exit=0)
        self.assertEqual(self.observe_link(d)["state"], "unknown")
        with patch.object(sw, "process_started", return_value="reused"):
            self.write_evidence()
            result = sw.observe_links(self.h, d, meta)[0]
            self.assertEqual(result["state"], "unknown")
            self.assertIsNone(result["pid_alive"])
        self.cli("continue", d.name, "ok", "--ack-uncertain", code=2)

    def test_link_waits_for_isolation_and_pins_actual_cwd(self):
        d, meta = self.job()
        meta["isolation"] = {"mode": "copy", "state": "pending"}
        sw.save_meta(d, meta)
        file = self.base / "link.json"
        file.write_text('{"id":"external","location":"local","evidence_path":"external.json"}')
        self.cli("jobs", "attach", d.name, "--round", "1", "--file", str(file), code=2)
        isolated = self.base / "isolated"
        isolated.mkdir()
        meta.update(cwd=str(isolated), isolation={"mode": "copy", "state": "ready"})
        sw.save_meta(d, meta)
        (isolated / "external.json").write_text(json.dumps({"v": 1, "id": "external", "state": "exited", "exit": 0, "updated_at": sw.now()}))
        self.write_evidence(state="failed", exit=1)
        self.cli("jobs", "attach", d.name, "--round", "1", "--file", str(file))
        self.assertEqual(self.observe_link(d)["state"], "complete")

    def test_prune_preserves_unresolved_advisory_link_without_dependencies(self):
        d, meta = self.job()
        meta.update(state="canceled", outcome="canceled")
        sw.save_meta(d, meta)
        self.attach_link(d, required=False)
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.write_evidence(state="exited", exit=0)
        self.cli("prune", "--days", "0")
        self.assertFalse(d.exists())

    def test_link_gates_queue_retry_confirmation_and_record_retention(self):
        d = self.add_queue("parent", "ok", "--max-attempts", "3")
        self.add_queue("child", "ok", "--depends-on", "parent")
        self.cli("queue", "tick")
        self.wait_queue_terminal("parent")
        self.attach_link(d)
        self.write_evidence()
        self.assertEqual(self.queue_states()["parent"], "awaiting_jobs")
        self.assertEqual(self.queue_states()["child"], "awaiting_jobs")
        self.cli("verify", d.name, code=1)
        self.cli("confirm", d.name, code=2)
        self.cli("queue", "retry", d.name, "--ack-uncertain", code=2)
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], [])
        self.assertEqual(len(sw.load_meta(d)["rounds"]), 1)
        self.cli("inbox", "--ack")
        self.cli("prune", "--days", "0")
        self.assertTrue(d.exists())
        self.write_evidence(state="exited", exit=0)
        self.cli("verify", d.name)
        self.cli("confirm", d.name)
        self.assertEqual(json.loads(self.cli("queue", "tick").stdout)["started"], ["child"])
        self.wait_queue_terminal("child")

    def test_link_attach_replay_conflict_and_stale_round(self):
        d = self.start("ok", "--verify", "true")
        self.assertFalse(json.loads(self.attach_link(d).stdout)["replayed"])
        self.assertTrue(json.loads(self.attach_link(d).stdout)["replayed"])
        file = self.base / "link.json"
        changed = json.loads(file.read_text())
        changed["stage"] = "changed"
        file.write_text(json.dumps(changed))
        self.cli("jobs", "attach", d.name, "--round", "1", "--file", str(file), code=2)
        self.write_evidence(state="exited", exit=0)
        self.cli("continue", d.name, "ok")
        self.cli("wait", d.name, "--timeout", "10")
        file = self.base / "link.json"
        file.write_text(json.dumps({"id": "late", "location": "local", "evidence_path": "external.json"}))
        self.cli("jobs", "attach", d.name, "--round", "1", "--file", str(file), code=2)
        self.assertEqual(json.loads(self.cli("jobs", "status", d.name).stdout)["jobs"], [])
        self.assertEqual(len(json.loads(self.cli("jobs", "status", d.name, "--round", "1").stdout)["jobs"]), 1)

    def test_queue_import_replay_preserves_original_owner_across_sessions(self):
        document = {"id": "cross-session", "defaults": {"cwd": str(self.cwd), "verify": "true"},
                    "tasks": [{"id": "a", "task": "ok"}]}
        self.env["DSH_SESSION_ID"] = "session-one"
        self.import_queue(document)
        self.env["DSH_SESSION_ID"] = "session-two"
        result = json.loads(self.import_queue(document).stdout)
        self.assertTrue(result["replayed"])
        self.assertEqual(sw.load_meta(self.h / "jobs/a")["owner"], "session-one")




if __name__ == "__main__":
    unittest.main(verbosity=2)
