"""Exercise real sweep decisions with synthetic incremental files and scripted IPC replies."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import offload_cache as cache


class Inspections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.state = self.home / "state"
        self.projects = set()
        self.helper = cache._health
        self.api = self.helper["inspect"].__globals__
        self.replies = Mock()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(cache.project_identity,"FILE",self.home/"registry.json"))
        for k, v in dict(HOME=self.home, STATE=self.state, DEV=self.home.stat().st_dev,
                         ENABLED=True, REGISTERED=self.projects, PROFILES=("debug",),
                         LIMIT=100 << 30, LOW=75 << 30, EXPIRE=48*3600, PREFER=12*3600,
                         FLOOR=6*3600, host_visible=lambda: True,
                         cache_config=lambda: ({"profiles": ["debug"], "automatic_cleanup": True},
                                               self.projects)).items():
            stack.enter_context(patch.object(cache, k, v, create=True))
        self.clock = Mock(wraps=time)
        self.clock.monotonic.return_value = 0
        self.delay = self.clock.sleep = Mock()
        stack.enter_context(patch.dict(self.api, exchange=self.replies, time=self.clock))
        cache.mkdir()
        cache.store("inspector-v1.json", {"mode": "inspector-v1"})

    def project(self, name="example"):
        root = self.home / "Projects" / name
        self.projects.add(root)
        inc = root / "target/debug/incremental"
        session = inc / "demo-123456789abc/s-123456789abc-1234567-working"
        session.mkdir(parents=True)
        proof = session / "query-cache.bin"
        proof.write_bytes(b"sample")
        (root / "Cargo.toml").write_text("[workspace]\n")
        (root / ".gitignore").write_text("/target/\n")
        (root / "target/CACHEDIR.TAG").write_bytes(cache.TAG)
        for lock in (".cargo-lock", ".cargo-build-lock", ".cargo-artifact-lock"):
            (inc.parent / lock).touch()
        for args in (["init", "-q"], ["add", "--all"], ["commit", "-qm", "fixture"]):
            subprocess.run(["/usr/bin/git", "-c", "user.name=Test", "-c",
                            "user.email=test@example.invalid", "-c", "core.hooksPath=/dev/null",
                            *args], cwd=root, env={"HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                                                   "PATH": "/usr/bin"}, check=True)
        past = time.time() - 60 * 3600
        for p in [*inc.rglob("*"), inc]:
            os.utime(p, (past, past))
        with cache.ledger() as db:
            row = cache.refresh(inc, None, root)
            row["use"] = past
            db["entries"][str(inc)] = row
        return root, proof

    def sweep(self, replies, apply=True):
        self.replies.side_effect = replies
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cache.sweep(apply)
        report = json.loads(out.getvalue())
        if apply:
            self.assertEqual(report, json.loads((self.state / "last-sweep.json").read_text()))
            event = json.loads((self.state / "events.jsonl").read_text().splitlines()[-1])
            self.assertEqual(event["outcome"], self.helper["sweep_outcome"](report))
        return report

    def health(self, current=True):
        return self.helper["health"](self.state, self.home, {"complete": current}, True, 100)

    def test_recovery_at_each_stage(self):
        _, proof = self.project()
        report = self.sweep([b"unknown", b"ready", b"unknown", b"unknown", b"idle",
                             b"unknown", b"ready"])
        self.assertFalse(proof.exists())
        self.assertEqual(len(report["removed"]), 1)
        self.assertEqual(self.replies.call_count, 7)
        self.assertEqual([c.args[0] for c in self.delay.call_args_list], [.1, .1, .25, .1])
        self.assertEqual(self.health()["last_sweep"]["retries"],
                         {"preflight": 1, "workspace": 2, "final": 1})

    def test_preflight_failure_even_without_candidates(self):
        with patch.object(cache, "trim", side_effect=AssertionError("must not start")):
            report = self.sweep([b"unknown"] * 3 + [b"ready"])
        self.assertEqual(report["held"], {})
        self.assertEqual(report["blocked_at"], "preflight")
        self.assertIn("last sweep blocked at preflight", self.health()["issues"])

    def test_workspace_failure_stops_remaining_candidates(self):
        files = [self.project(n)[1] for n in ("one", "two")]
        report = self.sweep([b"ready"] + [b"unknown"] * 3 + [b"ready"])
        self.assertEqual(self.replies.call_count, 5)
        self.assertEqual(report["blocked_at"], "workspace")
        self.assertIn("last sweep blocked at workspace", self.health()["issues"])
        self.assertTrue(all(p.exists() for p in files))

    def test_partial_sweep_preserves_first_decision(self):
        files = [self.project(n)[1] for n in ("one", "two")]
        report = self.sweep([b"ready", b"idle"] + [b"unknown"] * 3 + [b"ready"])
        self.assertEqual(sum(p.exists() for p in files), 1)
        self.assertEqual(len(report["removed"]), 1)
        self.assertEqual(self.health()["last_sweep"]["cleanup"], "partial")
        self.assertIn("last sweep partial at workspace", self.health()["issues"])

    def test_final_failure_never_replays_or_invalidates_cleanup(self):
        _, proof = self.project()
        with patch.object(cache, "erase", wraps=cache.erase) as erase:
            report = self.sweep([b"ready", b"idle"] + [b"unknown"] * 3)
            self.assertEqual(sum(len(c.args) == 2 for c in erase.call_args_list), 1)
        self.assertFalse(proof.exists())
        self.assertEqual(self.replies.call_count, 5)
        self.assertEqual(len(report["removed"]), 1)
        status = self.health()
        self.assertEqual(status["last_sweep"]["cleanup"], "completed")
        self.assertEqual(status["last_sweep"]["final_check"], "incomplete")
        self.assertIn("last sweep final inspection incomplete", status["warnings"])
        self.assertFalse(any("sweep" in x for x in status["issues"]))
        self.assertIn("inspection blocked", self.health(False)["issues"])

    def test_no_retry_for_hard_failures_or_busy(self):
        root, proof = self.project()
        for reply in (b"busy", b"outside", b"ready", b"", b"idle\n", TimeoutError(),
                      PermissionError(), ConnectionResetError()):
            with self.subTest(reply=reply):
                self.replies.reset_mock()
                r = self.sweep([b"ready", reply, b"ready"])
                self.assertEqual(self.replies.call_count, 3)
                self.assertEqual(r["workspace_retries"], 0)
                self.assertEqual(r["blocked_at"], None if reply == b"busy" else "workspace")
                self.assertTrue(proof.exists())
        self.delay.assert_not_called()

    def test_busy_after_unknown_preserves_files(self):
        _, proof = self.project()
        report = self.sweep([b"ready", b"unknown", b"busy", b"ready"])
        self.assertEqual(list(report["held"].values()), ["open process"])
        self.assertTrue(proof.exists())

    def test_changes_while_waiting_preserve_cache(self):
        root, proof = self.project()
        self.delay.side_effect = lambda _: (root / "new.txt").write_text("work")
        report = self.sweep([b"ready", b"unknown", b"ready"])
        self.assertIn("uncommitted work", report["held"].values())
        self.assertTrue(proof.exists())

    def test_replaced_workspace_during_retry_stops(self):
        root, proof = self.project()
        def replace(_):
            root.rename(root.with_name("previous"))
            root.mkdir()
        self.delay.side_effect = replace
        r = self.sweep([b"ready", b"unknown", b"ready"])
        self.assertEqual(r["blocked_at"], "workspace")
        self.assertTrue((root.with_name("previous") / proof.relative_to(root)).exists())

    def test_no_retry_after_time_window(self):
        self.replies.return_value = b"unknown"
        with patch.object(self.clock, "monotonic", side_effect=[0, 2]):
            self.assertRaises(ValueError, self.helper["inspect"])
        self.assertEqual(self.replies.call_count, 1)
        self.delay.assert_not_called()

    def test_first_idle_after_worktree_changed(self):
        root, proof = self.project()
        def reply(message):
            if message.startswith(b"workspace"):
                (root / "Cargo.toml").write_text("[workspace]\n# ongoing work\n")
                return b"idle"
            return b"ready"
        report = self.sweep(reply)
        self.assertFalse(report["removed"])
        self.assertTrue(proof.exists())

    def test_rewrite_preserving_size_and_mtime(self):
        root, proof = self.project()
        def reply(message):
            if message.startswith(b"workspace"):
                st = proof.stat()
                proof.write_bytes(b"edited")
                os.utime(proof, ns=(st.st_atime_ns, st.st_mtime_ns))
                return b"idle"
            return b"ready"
        report = self.sweep(reply)
        self.assertFalse(report["removed"])
        self.assertEqual(proof.read_bytes(), b"edited")

    def test_both_inspectors_skip_unused_direct_probe(self):
        fake = dict(cache._processes, paths=Mock(side_effect=AssertionError("unused direct scan")),
                    host_visible=lambda: True)
        with patch.dict(self.api, review_selection=lambda state: "/mnt/example"):
            self.replies.side_effect = [b"ready", b"reviewok"]
            report = self.helper["diagnostics"](fake, self.state)
            self.assertTrue(report["complete"] and report["review_complete"])
            fake["paths"].assert_not_called()

    def test_late_idle_is_rejected(self):
        root, _ = self.project()
        self.replies.side_effect = [b"unknown", b"idle"]
        self.clock.monotonic.side_effect = [0, 0, .1, .15, 1.1]
        self.assertRaises(ValueError, self.helper["inspect"], root)
        self.assertEqual(self.replies.call_count, 2)
        self.assertEqual(self.replies.call_args.kwargs, {"deadline": 1.0})

    def test_selection_and_host_visibility_rechecked(self):
        fake = dict(cache._processes, paths=lambda **kw: set(), host_visible=lambda: True)
        def change(message):
            (self.state / "inspector-v1.json").unlink()
            return b"ready"
        self.replies.side_effect = change
        self.assertFalse(self.helper["diagnostics"](fake, self.state)["complete"])
        self.replies.side_effect = [b"ready"]
        fake["host_visible"] = Mock(side_effect=[True, False])
        self.assertFalse(self.helper["diagnostics"](fake, self.state, force=True)["complete"])

    def test_changes_to_cache_or_lock_during_wait(self):
        root, proof = self.project()
        lock = root / "target/debug/.cargo-lock"
        def replace_lock(_):
            lock.rename(lock.with_suffix(".old"))
            lock.touch()
        self.delay.side_effect = replace_lock
        r = self.sweep([b"ready", b"unknown", b"idle", b"ready"])
        self.assertIn("Cargo lock changed", r["held"].values())
        self.assertTrue(proof.exists())
        self.delay.side_effect = lambda _: proof.write_bytes(b"changed")
        r = self.sweep([b"ready", b"unknown", b"ready"])
        self.assertIn("cache changed during inspection", r["held"].values())
        self.assertEqual(proof.read_bytes(), b"changed")

    def test_pin_added_while_waiting_preserves_cache(self):
        root, proof = self.project()
        pin = root / ".offload-keep"
        (root / ".git/info/exclude").write_text("/.offload-keep\n")
        self.delay.side_effect = lambda _: pin.touch()
        report = self.sweep([b"ready", b"unknown", b"idle", b"ready"])
        self.assertIn("changed or pinned", report["held"].values())
        self.assertFalse(report["removed"])
        self.assertTrue(proof.exists())

    def test_warning_exit_and_monitor(self):
        self.sweep([b"ready", b"unknown", b"unknown", b"unknown"])
        disk = Mock(free=100 << 30, total=200 << 30)
        with (patch.dict(cache._health, diagnostics=lambda *args: {"complete": True}),
              patch("shutil.disk_usage", return_value=disk),
              patch("subprocess.run") as notify, patch("os.access", return_value=True),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(cache.health_command(["health"], True), 0)
            self.assertEqual(cache.health_command(["monitor"], True), 0)
            notify.assert_not_called()
            logged = json.loads((self.state / "health.json").read_text())
            self.assertTrue(logged["ok"])
            self.assertEqual(logged["warnings"], ["last sweep final inspection incomplete"])
        with patch.dict(cache._health, diagnostics=lambda *args: {"complete": False}):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cache.health_command(["health"], True), 1)

    def test_no_review_retry(self):
        root, _ = self.project()
        self.replies.return_value = b"unknown"
        fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            self.assertRaises(ValueError, self.helper["review_idle"], root, fd)
        finally:
            os.close(fd)
        self.assertEqual(self.replies.call_count, 1)
        self.delay.assert_not_called()

    def test_legacy_report_and_preview(self):
        _, proof = self.project()
        r = self.sweep([b"ready", b"unknown", b"idle", b"ready"], apply=False)
        self.assertEqual(len(r["would_remove"]), 1)
        self.assertTrue(proof.exists())
        self.assertFalse((self.state / "last-sweep.json").exists())
        del r["blocked_at"], r["workspace_retries"]
        r.update(applied=True, held={"one": "uncommitted work"})
        r["after"]["process_check"] = {"complete": False}
        cache.store("last-sweep.json", r)
        self.assertEqual(self.health()["last_sweep"]["cleanup"], "completed")
        r["held"]["two"] = "Incomplete inspector result. Cleanup stopped."
        cache.store("last-sweep.json", r)
        self.assertEqual(self.health()["last_sweep"]["blocked_at"], "workspace")


if __name__ == "__main__":
    unittest.main(verbosity=2)
