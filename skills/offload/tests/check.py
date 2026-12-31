"""Isolated integration and policy tests. No NAS, active installation or user ledger needed."""

import argparse
import contextlib
import fcntl
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--cargo", type=Path, help="Optional absolute real cargo path for an offline build/rebuild test"
)
options = parser.parse_args()


def command(*args, good=True, **kwargs):
    result = subprocess.run(args, check=False, capture_output=True, text=True, **kwargs)
    if (result.returncode == 0) != good:
        raise AssertionError(
            f"{args} returned {result.returncode}\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout


class SafetyTests:
    @contextlib.contextmanager
    def mock_run(self):
        fake = review.helper["allocate"].__globals__
        with (
            patch.dict(fake, verify=lambda *a: None),
            patch.object(review, "verify"),
            patch.dict(review._processes, host_visible=lambda: True),
            patch.object(review, "retire", side_effect=AssertionError("unexpected removal")),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            item = review.start("Project-A", "fixture")
            directory = review.location(item)
            (directory / "proof").write_text("preserve")
            yield item, directory, review.state / (item["id"] + ".json")
            self.assertEqual((directory / "proof").read_text(), "preserve")

    def test_review_versions_and_unknown_flags(self):
        with self.mock_run() as (item, directory, path):
            ident = item["id"]
            self.assertEqual(len(ident.rsplit("_", 1)[1]), 16)
            self.assertEqual(item["format_version"], 2)
            marker = directory / review.marker
            before = path.read_bytes()
            original = marker.read_bytes()
            self.assertEqual(json.loads(original)["scope"], item["scope"])
            for edits in ({"format_version": 3}, {"format_version": 2.0},
                          {"format_version": True}, {"protection": "retain"},
                          {"status": "frozen"}, {"scope": "mismatch"}):
                changed = json.dumps(dict(item, **edits)).encode()
                path.write_bytes(changed)
                for action in ("finish", "reopen", "keep", "hold"):
                    with self.assertRaises(ValueError):
                        review.change(action, ident)
                self.assertEqual(path.read_bytes(), changed)
                self.assertEqual(marker.read_bytes(), original)
                self.assertIn(("protected", ident, None, ""), list(review.listing()))
            path.write_bytes(b'{"status":"held",' + before[1:])
            with self.assertRaises(ValueError):
                review.change("finish", ident)
            path.write_bytes(before)
            with patch.dict(review.helper, SHARE="other.example.invalid:/different"):
                with self.assertRaisesRegex(ValueError, "destination changed"):
                    review.change("finish", ident)
            for edits in ({"protected": True}, {"format_version": 3}, {"format_version": 2.0}):
                marker.write_text(json.dumps(dict(json.loads(original), **edits)))
                with self.assertRaisesRegex(ValueError, "marker mismatch"):
                    review.change("finish", ident)
            marker.write_bytes(original)

            def protect(*args):
                path.write_text(json.dumps(dict(item, status="held")))

            with patch.object(review, "idle", protect), self.assertRaisesRegex(ValueError, "changed"):
                review.change("finish", ident)
            self.assertEqual(review.load_record(path)["status"], "held")

    def test_known_legacy_review_and_future_fields(self):
        with self.mock_run() as (item, directory, path):
            legacy = {k: v for k, v in item.items() if k not in ("format_version", "scope")}
            legacy["id"] = item["id"][:-4]
            ident = legacy["id"]
            old = review.location(legacy)
            directory.rename(old)
            old_path = path.with_name(ident + ".json")
            path.rename(old_path)
            old_path.write_text(json.dumps(legacy))
            stamp = old / review.marker
            stamp.write_text(json.dumps({k: legacy[k] for k in ("id", "project", "token", "created")}))
            try:
                self.assertEqual(review.load_record(old_path), legacy)
                fd = os.open(old, review.FLAGS)
                try:
                    review.validate(fd, legacy)
                    with self.assertRaises(ValueError):
                        review.validate(fd, dict(legacy, future_protection=True))
                finally:
                    os.close(fd)
                review.change("hold", ident)
                with self.assertRaises(ValueError):
                    review.change("finish", ident)
                review.change("reopen", ident)
                for extra in ({"format_version": 999}, {"future_protection": True}):
                    old_path.write_text(json.dumps(dict(legacy, **extra)))
                    with self.assertRaises(ValueError):
                        review.change("finish", ident)
            finally:
                old.rename(directory)
                old_path.rename(path)

    def test_review_writer_preserving_timestamp(self):
        with self.mock_run() as (item, directory, path):
            proof = directory / "proof"
            before = path.read_bytes()
            def rewrite(*args):
                st = proof.stat()
                proof.write_text("modified")
                os.utime(proof, ns=(st.st_atime_ns, st.st_mtime_ns))
            with patch.object(review, "idle", rewrite), self.assertRaisesRegex(ValueError, "changed"):
                review.change("finish", item["id"])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(proof.read_text(), "modified")
            proof.write_text("preserve")

    def test_process_errors_and_normal_exit(self):
        with tempfile.TemporaryDirectory(dir=self.home) as tmp:
            root = Path(tmp)
            me = root / str(os.getpid())
            other = root / str(os.getpid() + 1)
            for p in (me, other):
                (p / "fd").mkdir(parents=True)
                (p / "cwd").symlink_to(root)
                (p / "exe").symlink_to(root / "program")
            link = other / "fd/3"
            link.symlink_to(root / "work/file")
            real = os.readlink
            for module in (review, cache):
                scan = module._processes["paths"]
                with patch.dict(scan.__globals__, Path=lambda name: root, host_visible=lambda: True):
                    self.assertIn(str(root / "work/file"), scan())

                    def simulate(item):
                        if item == link:
                            raise error
                        return real(item)

                    for error in (PermissionError(), OSError("I/O failure"), FileNotFoundError()):
                        with patch.object(os, "readlink", simulate), self.assertRaises(ValueError):
                            scan()
                    with patch.object(Path, "iterdir", side_effect=PermissionError()):
                        with self.assertRaises(ValueError):
                            scan()
                    with patch.object(Path, "iterdir", return_value=[]), self.assertRaises(ValueError):
                        scan()

                    def close(item):
                        if item == link:
                            link.unlink()
                        return real(item)

                    with patch.object(os, "readlink", close):
                        self.assertNotIn(str(root / "work/file"), scan())
                    link.symlink_to(root / "work/file")
                    gone = root / "99999999"
                    original = Path.iterdir
                    with patch.object(Path, "iterdir", lambda p: iter([me, gone]) if p == root else original(p)):
                        self.assertIn(str(root), scan())

    def test_incomplete_view_blocks_review_and_cache(self):
        with self.mock_run() as (item, directory, path):
            original = path.read_bytes()
            scan = review._processes["paths"]
            with (
                patch.dict(scan.__globals__, host_visible=lambda: True),
                patch.object(Path, "iterdir", side_effect=PermissionError()),
                self.assertRaisesRegex(ValueError, "Incomplete process"),
            ):
                review.change("finish", item["id"])
            self.assertEqual(path.read_bytes(), original)
            with patch.dict(review._processes, paths=lambda **kw: {str(directory / "proof")}):
                with self.assertRaisesRegex(ValueError, "in use"):
                    review.change("finish", item["id"])

        w = self.home / "Projects/isolated"
        inc = w / "target/debug/incremental"
        session = inc / "demo-123456789abc/s-123456789abc-1234567-working"
        session.mkdir(parents=True)
        (w / "Cargo.toml").touch()
        (w / ".git").mkdir()
        (w / "target/CACHEDIR.TAG").write_bytes(cache.TAG)
        for lock in (".cargo-lock", ".cargo-build-lock", ".cargo-artifact-lock"):
            (inc.parent / lock).touch()
        proof = session / "query-cache.bin"
        proof.write_bytes(b"preserve")
        row = cache.refresh(inc, None, w)
        self.assertTrue(row["valid"])
        row["use"] = time.time() - 60 * 3600
        key = str(inc)
        db = dict(entries={key: row}, leases={}, pins=[])
        with (
            patch.object(cache, "REGISTERED", {w}, create=True),
            patch.object(cache, "ENABLED", True, create=True),
            patch.object(cache, "git_guard", return_value=w),
            patch.object(cache, "host_visible", return_value=True),
            patch.dict(cache._processes["paths"].__globals__, host_visible=lambda: True),
            patch.object(Path, "iterdir", side_effect=PermissionError()),
            patch.object(cache, "erase", side_effect=AssertionError("unexpected removal")),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertFalse(cache.process_status()["complete"])
            for apply in (False, True):
                removed, held = cache.trim(db, apply=apply)
                self.assertEqual(removed, [])
                self.assertIn("Incomplete process", held[key])
                self.assertIn(key, db["entries"])
            self.assertEqual(proof.read_bytes(), b"preserve")


class Kit(SafetyTests, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="offload-test-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.home = Path(cls.tmp.name).resolve()
        cls.bin = cls.home / ".local/bin"
        cls.config = cls.home / ".config/offload-kit/config.json"
        cls.lib = cls.home / ".local/share/offload-kit/lib"
        cls.mount = cls.home / "mock-share"
        cls.mount.mkdir()
        cls.work = cls.home / "Project A"
        cls.work.mkdir()
        cls.env = patch.dict(
            os.environ,
            {
                "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
                "CARGO_HOME": str(cls.home / ".cargo"),
                "HOME": str(cls.home),
                "GIT_CONFIG_NOSYSTEM": "1",
            },
        )
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        for name in list(os.environ):
            if name.startswith(
                ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX", "GIT_CONFIG_", "RUSTC", "CARGO_")
            ) and name not in {"GIT_CONFIG_NOSYSTEM", "CARGO_HOME"}:
                del os.environ[name]
        cls.installer = [
            sys.executable,
            "-IB",
            SOURCE / "install.py",
            "--agents",
            "both",
            "--units",
        ]
        cls.installer.append("--cache-only")
        preview = command(*cls.installer)
        assert "Cache inspection available" in preview or "Cache cleanup blocked" in preview
        assert not cls.config.exists()
        command(*cls.installer, "--install")
        cls.cfg = json.loads(cls.config.read_text())
        assert cls.cfg["cache"]["automatic_cleanup"] is False
        cls.cfg["media"].update(mount=str(cls.mount), source="example.test:/unit-tests")
        cls.cfg["projects"]["Project-A"] = [str(cls.work)]
        if options.cargo:
            cls.cfg["cache"]["cargo"] = str(options.cargo)
        cls.config.write_text(json.dumps(cls.cfg))
        sys.path.insert(0, str(cls.lib))
        global cache, output, reuse, review
        import offload_cache as cache
        import media
        # Run the real installer and write/read check against only a simulated mount.
        cls.media_install = [*cls.installer[:-1], "--media", "Project-A", "--install"]
        with (patch.object(media, "verify_mount"),
              patch.object(sys, "argv", cls.media_install[2:]),
              contextlib.redirect_stdout(io.StringIO())):
            runpy.run_path(str(SOURCE / "install.py"), run_name="__main__")
            self_check = media.prepare("Project-B", True)
            media.activate("Project-B", self_check)
        import output
        import reuse
        import review

        cache.configure()
        cache.mkdir()
        review.state.mkdir(mode=0o700)
        command(cls.bin / "offload-cache", "plan")

    def test_registry_preserves_media_and_review_scope(self):
        from project_identity import Catalog
        rec=dict(id="prj-"+"a"*32,name="New Title!",aliases=["Old"],media="Project-A",
                 roots={},retired=[],moves=[])
        cat=Catalog(dict(version=1,revision=1,projects={"demo":rec},history=[]))
        with patch("project_identity.read",return_value=cat):
            self.assertEqual(output.project_name("New Title!"),"Project-A")
            self.assertEqual(reuse.project_name("Old"),"Project-A")
            self.assertEqual(review.helper["project_name"]("New Title!"),"Project-A")
            with patch.object(output,"PROJECTS",{"Project-B"}):
                self.assertRaises(ValueError,output.project_name,"New Title!")
            with patch.object(review,"start") as start, patch.object(
                    sys,"argv",["creative-review","start","New Title!","proof"]):
                review.main()
                start.assert_called_once_with("Project-A","proof")

    def test_scoped_review_inspector(self):
        observer = runpy.run_path(str(SOURCE / "inspector/observer.py"))
        match = observer["review_path"]
        root = b"/mnt/test/Creative"
        ident = b"20261019T110010Z_Task_0123456789abcdef"
        top = root + b"/Project-A/04-Review/One-Time/" + ident
        self.assertTrue(match(root, top))
        self.assertTrue(match(root, top[:-4]))
        for path in (root, top[:-1], top + b"/file", top.replace(b"Creative", b"Creative2"),
                     top.replace(b"Project-A", b".."), top.replace(b"One-Time", b"saved"),
                     top.replace(b"04-Review", b"05-Exports"), top + b"\n"):
            self.assertFalse(match(root, path))
        # A review caller exempts exactly one handle. Its own other files still count.
        with tempfile.TemporaryDirectory() as d:
            proc = Path(d)
            (proc / "fd").mkdir()
            (proc / "exe").symlink_to("/usr/bin/python3")
            (proc / "cwd").symlink_to("/")
            exempt = proc / "fd/3"
            exempt.symlink_to(top)
            self.assertFalse(observer["process_busy"](proc, top, exempt))
            self.assertTrue(observer["process_busy"](proc, top))
            (proc / "fd/4").symlink_to(top + b"/proof")
            self.assertTrue(observer["process_busy"](proc, top, exempt))

    def test_review_inspector_requires_fresh_explicit_finish(self):
        fake = review.helper["allocate"].__globals__
        api = review._health["review_idle"].__globals__
        with (tempfile.TemporaryDirectory() as temp,
              patch.object(review, "inspector_state", Path(temp)),
              patch.dict(fake, verify=lambda *a: None),
              patch.object(review, "verify"),
              patch.dict(review._processes, host_visible=lambda: True),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            item = review.start("Project-A", "review-test")
            ident = item["id"]
            folder = review.location(item)
            proof = folder / "report"
            proof.write_text("preserve")
            registry = review.state / (ident + ".json")
            before = registry.read_bytes()
            with patch.dict(api, exchange=lambda message: b"ready"):
                self.assertRaises(ValueError, review.preflight, True)
            self.assertIsNone(review.selection())
            with patch.dict(api, exchange=lambda message: b"reviewok"):
                review.preflight(True)
                self.assertEqual(review.selection(), str(review.review_base))
            requests = []
            def clear(message):
                requests.append(message)
                self.assertTrue(message.startswith(b"review-v1\0"))
                self.assertEqual(message.split(b"\0")[2], os.fsencode(folder))
                return b"clear"
            with patch.dict(api, exchange=clear):
                review.change("check", ident)
                self.assertRaises(ValueError, review.change, "finish", ident[:-1])
                self.assertRaises(ValueError, review.change, "approve", ident)
                self.assertEqual(len(requests), 1)
            self.assertEqual(registry.read_bytes(), before)
            for response in (b"unknown", b"busy", b"idle", b"reviewok", b"outside", b"clear\n", b""):
                with patch.dict(api, exchange=lambda message: response):
                    self.assertRaises(ValueError, review.change, "finish", ident)
            def timeout(message):
                raise TimeoutError()
            with patch.dict(api, exchange=timeout):
                self.assertRaises(TimeoutError, review.change, "finish", ident)
            self.assertEqual(registry.read_bytes(), before)
            self.assertEqual(proof.read_text(), "preserve")
            with patch.dict(api, exchange=clear):
                review.change("hold", ident)
                self.assertRaises(ValueError, review.change, "finish", ident)
                review.change("reopen", ident)
                self.assertEqual(len(requests), 1)
                self.assertTrue(proof.exists())
                review.change("finish", ident)
                self.assertEqual(len(requests), 2)
                self.assertFalse(folder.exists())
                self.assertEqual(review.load_record(registry)["status"], "finished")
                self.assertRaises(ValueError, review.change, "finish", ident)

    def test_review_selection_does_not_change_cache(self):
        health = cache._health
        fake = dict(cache._processes, paths=lambda **kwargs: set(), host_visible=lambda: True)
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            marker = state / "review-inspector-v1.json"
            review.write(marker, {"mode": "review-v1", "base": "/mnt/test/Creative"})
            api = health["review_probe"].__globals__
            with patch.dict(api, exchange=lambda message: b"ready"):
                result = health["diagnostics"](fake, state)
                self.assertTrue(result["complete"])
                self.assertFalse(result["review_complete"])
            with patch.dict(api, exchange=lambda message: b"reviewok"):
                result = health["diagnostics"](fake, state)
                self.assertTrue(result["review_complete"])
                self.assertEqual(result["review_mode"], "inspector")
                self.assertEqual(result["mode"], "direct")
                marker.write_text('{"mode":"unknown"}')
                self.assertFalse(health["diagnostics"](fake, state)["review_complete"])

    def test_inspector_protocol_and_holds(self):
        helper = cache._health
        api = helper["inspect"].__globals__
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            with patch.dict(api, exchange=lambda message: b"idle"):
                self.assertEqual(helper["inspect"](directory), set())
                self.assertRaises(ValueError, helper["inspect"])
            with patch.dict(api, exchange=lambda message: b"busy"):
                self.assertEqual(helper["inspect"](directory), {str(directory)})
            for reply in (b"", b"idle\n", b"idleextra", b"unknown", b"ready", b"outside"):
                with patch.dict(api, exchange=lambda message, **kwargs: reply):
                    self.assertRaises(ValueError, helper["inspect"], directory)
            marker = directory / "inspector-v1.json"
            marker.write_text('{"mode":"inspector-v1"}')
            marker.chmod(0o600)
            with (patch.object(cache, "STATE", directory),
                  patch.object(cache, "host_visible", return_value=True),
                  patch.dict(api, exchange=lambda message: (_ for _ in ()).throw(TimeoutError())),
                  patch.dict(cache._processes, paths=lambda **kwargs: set())):
                self.assertFalse(cache.process_status()["complete"])
                self.assertRaises(cache.ProcessHold, cache.open_processes, directory)
                marker.write_text('{"mode":"unexpected"}')
                self.assertRaises(cache.ProcessHold, cache.open_processes, directory)

    def test_watchdog_freshness_budget_and_alerts(self):
        helper = cache._health
        with tempfile.TemporaryDirectory() as root:
            d = Path(root)
            def health(ok=True):
                return helper["health"](d, d, {"complete": ok}, True, 100)
            self.assertIn("no completed sweep", health()["issues"])
            f = d / "last-sweep.json"
            f.write_text(json.dumps(dict(applied=True, held={}, removed=[],
                before=dict(process_check={"complete": True}), after=dict(
                process_check={"complete": True}, estimated_gib=91))))
            os.utime(f, (time.time() - 6000,) * 2)
            report = health(False)
            self.assertNotIn("unreadable sweep report", report["issues"])
            for item in ("inspection blocked", "sweep overdue", "cache near budget"):
                self.assertIn(item, report["issues"])
            def save(name, data):
                (d / name).write_text(json.dumps(data))
            with patch("subprocess.run") as notify, patch("os.access", return_value=True):
                helper["warn"](d, report, save)
                helper["warn"](d, report, save)
                self.assertEqual(notify.call_count, 1)
                helper["warn"](d, {"issues": []}, save)
                self.assertEqual(notify.call_count, 2)
            self.assertFalse((d / "ledger.json").exists())

    def test_inspector_is_opt_in_and_separate_from_reviews(self):
        helper = cache._health
        with tempfile.TemporaryDirectory() as root:
            fake = dict(cache._processes)
            def denied(**kwargs):
                raise fake["IncompleteView"]("denied")
            fake.update(paths=denied, host_visible=lambda: True)
            state = Path(root)
            with patch.dict(helper["diagnostics"].__globals__, inspect=lambda **kwargs: set()):
                self.assertFalse(helper["diagnostics"](fake, state)["complete"])
                check = helper["diagnostics"](fake, state, force=True)
                self.assertTrue(check["complete"])
                self.assertFalse(check["review_complete"])
                self.assertFalse(helper["selected"](state))
                fake.update(host_visible=lambda: False)
                self.assertFalse(helper["diagnostics"](fake, state, force=True)["complete"])

    def test_install_is_private_and_idempotent(self):
        before = self.config.read_bytes()
        import media
        with (patch.object(media, "verify_mount"),
              patch.object(sys, "argv", self.media_install[2:]),
              contextlib.redirect_stdout(io.StringIO())):
            runpy.run_path(str(SOURCE / "install.py"), run_name="__main__")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.config.stat().st_mode & 0o077, 0)
        for agent in [".agents", ".claude"]:
            self.assertEqual(
                (self.home / agent / "skills/offload/SKILL.md").read_bytes(),
                (SOURCE / "SKILL.md").read_bytes(),
            )
        alternate = self.home / "other"
        tool = alternate / ".local/bin/offload-cache"
        tool.parent.mkdir(parents=True)
        tool.write_text("preserve")
        command(*self.installer, "--install", good=False, env=dict(os.environ, HOME=str(alternate)))
        self.assertEqual(tool.read_text(), "preserve")
        self.assertFalse((alternate / ".config/offload-kit").exists())

    def test_no_nas_and_cache_only(self):
        with tempfile.TemporaryDirectory() as home:
            d = Path(home)
            env = dict(os.environ, HOME=home)
            install = [sys.executable, "-IB", SOURCE / "install.py"]
            tools = d / ".local/bin"
            cfg = d / ".config/offload-kit/config.json"
            project = d / "existing"
            project.mkdir()
            original = project / "concept.txt"
            original.write_text("original")
            command(*install, "--install", good=False, env=env)
            self.assertFalse(cfg.exists())
            command(*install, "--init-config", env=env)
            self.assertTrue(cfg.exists())
            self.assertFalse(tools.exists())
            attempt = [*install, "--media", "Project-A", "--agents", "both", "--install"]
            command(*attempt, good=False, env=env)
            self.assertFalse(tools.exists())
            local = d / "ordinary-folder"
            local.mkdir()
            data = json.loads(cfg.read_text())
            data["media"].update(mount=str(local), source="files.example.test:/demo")
            cfg.write_text(json.dumps(data))
            command(*attempt, good=False, env=env)
            self.assertFalse(tools.exists())
            self.assertFalse((d / ".agents/skills/offload").exists())
            self.assertFalse(list(local.iterdir()))
            self.assertFalse(list(cfg.parent.glob("*.verified")))
            command(*install, "--cache-only", "--agents", "both", "--install", env=env)
            self.assertEqual(command(tools / "offload-media", "status", "Project-A", env=env).strip(), "inactive")
            for name in ("creative-output", "creative-review", "creative-reuse"):
                self.assertFalse(os.path.lexists(tools / name))
            command(tools / "offload-cache", "plan", env=env)
            linked = d / ".claude/skills/offload"
            self.assertTrue((linked / "tests/check.py").is_file())
            command(sys.executable, "-IB", "install.py", "--init-config", cwd=linked, env=env)
            command(sys.executable, "-IB", "install.py", "--media", "Project-A",
                    "--install", cwd=linked, env=env, good=False)
            self.assertFalse((tools / "creative-output").exists())
            command(*install, "--cache-only", "--agents", "both", "--install", env=env)
            self.assertEqual(original.read_text(), "original")
            self.assertFalse(list(local.iterdir()))

    def test_media_activation(self):
        import media
        old = self.config.read_bytes()
        item = "Project-C"
        try:
            data = json.loads(old)
            data["projects"][item] = []
            self.config.write_text(json.dumps(data))
            self.assertEqual(media.status(item), "inactive")
            with patch.object(media, "verify_mount"):
                media.prepare(item, False)
                self.assertFalse(media.receipt(item).exists())
                project = self.mount / "Creative" / item
                self.assertFalse(project.exists())
                for operation, error in (("write", PermissionError()), ("pread", OSError())):
                    with patch.object(os, operation, side_effect=error), self.assertRaises(OSError):
                        media.prepare(item, True)
                    self.assertFalse(list(project.iterdir()))
                    self.assertEqual(media.status(item), "inactive")
                proof = media.prepare(item, True)
                self.assertFalse(list(project.iterdir()))
                self.assertEqual(media.status(item), "inactive")
                media.activate(item, proof)
                self.assertEqual(media.status(item), "active")
                self.assertEqual(media.receipt(item).stat().st_mode & 0o777, 0o600)
                data["media"]["source"] = "another.example.test:/different"
                self.config.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    media.status(item)
            self.config.write_bytes(old)
            with self.assertRaises(RuntimeError):
                media.status("Project-A")
        finally:
            self.config.write_bytes(old)

    def test_mount_and_bad_labels(self):
        before = set(self.mount.iterdir())
        for p, t in [
            ("Project-A", "Sample"),
            ("NotRegistered", "Sample"),
            ("Project-A", "../escape"),
        ]:
            command(self.bin / "creative-output", p, "exports", t, "--create", good=False)
        command(self.bin / "creative-review", "start", "Project-A", "Smoke", good=False)
        self.assertEqual(set(self.mount.iterdir()), before)

        # Feed only the mount metadata parser simulated kernel lines.
        def table(name, *a, **kw):
            if "fdinfo" in name:
                return io.StringIO("mnt_id: 123\n")
            return io.StringIO(f"123 0 0:0 / {self.mount} ro - nfs4 {output.SHARE} rw\n")

        with patch("builtins.open", table), self.assertRaises(RuntimeError):
            output.verify(123, True)

    def test_independent_runs_and_collision(self):
        def runonce():
            out = io.StringIO()
            with (
                patch.object(
                    sys, "argv", ["creative-output", "Project-A", "exports", "preview", "--create"]
                ),
                contextlib.redirect_stdout(out),
            ):
                output.main()
            return Path(out.getvalue().strip())

        with patch.object(output, "verify"):
            a, b = runonce(), runonce()
            self.assertNotEqual(a, b)
            for run, data in ((a, "first"), (b, "second")):
                (run / "preview.dat").write_text(data)
            with self.assertRaises(FileExistsError):
                output.allocate(list(a.relative_to(self.mount).parts), True)
            self.assertEqual((a / "preview.dat").read_text(), "first")
            self.assertEqual((b / "preview.dat").read_text(), "second")

    def test_review_decisions(self):
        fake = review.helper["allocate"].__globals__
        with (
            patch.dict(fake, verify=lambda *a: None),
            patch.object(review, "verify"),
            patch.object(review, "idle"),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            item = review.start("Project-A", "run")
            ident = item["id"]
            d = review.location(item)
            (d / "proof").write_text("sample")
            review.change("hold", ident)
            with self.assertRaises(ValueError):
                review.change("finish", ident)
            review.change("reopen", ident)
            with patch.dict(review._processes, host_visible=lambda: True):
                (d / "link").symlink_to(self.config)
                with self.assertRaises(ValueError):
                    review.change("finish", ident)
                (d / "link").unlink()
                review.change("finish", ident)
            self.assertFalse(d.exists())
            saved = review.start("Project-A", "save")
            review.change("keep", saved["id"])
            with self.assertRaises(ValueError):
                review.change("finish", saved["id"])
            self.assertTrue(review.location(saved).is_dir())

    def test_reuse_checks_content_and_context(self):
        def call(*args):
            out = io.StringIO()
            with (
                patch.object(sys, "argv", ["creative-reuse", *map(str, args)]),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                status = reuse.main()
            return status, out.getvalue().strip()

        with patch.object(reuse, "verify"):
            d = self.mount / "Creative/Project-A/06-Studies/sample"
            d.mkdir(parents=True)
            a = d / "first.dat"
            b = self.home / "second.dat"
            recipe = self.home / "example-recipe"
            a.write_bytes(b"one")
            b.write_bytes(b"one")
            recipe.write_text("tool=1 seed=17 input=abc")
            self.assertEqual(call("record", "Project-A", a, "--recipe", recipe), (0, str(a)))
            self.assertEqual(call("match", "Project-A", b), (0, str(a)))
            self.assertEqual(call("lookup", "Project-A", recipe), (0, str(a)))
            self.assertEqual(call("match", "Project-B", b)[0], 1)
            recipe.write_text("tool=1 seed=18 input=abc")
            self.assertEqual(call("lookup", "Project-A", recipe)[0], 1)
            a.write_bytes(b"two")
            self.assertEqual(call("match", "Project-A", b)[0], 1)
            self.assertEqual(a.read_bytes(), b"two")
            with self.assertRaises(ValueError):
                call("record", "Project-A", a)
            with self.assertRaises(ValueError):
                call("record", "Project-A", self.mount / "Creative/Project-A/04-Review/item")
            link = d / "alias"
            link.symlink_to(b)
            with self.assertRaises(OSError):
                call("record", "Project-A", link)

    def test_conflicting_recipes(self):
        d = self.mount / "Creative/Project-A/05-Exports/different"
        d.mkdir(parents=True)
        recipe = self.home / "ambiguous-recipe"
        recipe.write_text("seed=14")
        with patch.object(reuse, "verify"), contextlib.redirect_stdout(io.StringIO()):
            for name in ("red", "blue"):
                result = d / name
                result.write_text(name)
                with patch.object(
                    sys,
                    "argv",
                    ["creative-reuse", "record", "Project-A", str(result), "--recipe", str(recipe)],
                ):
                    self.assertEqual(reuse.main(), 0)
            with (
                patch.object(sys, "argv", ["creative-reuse", "lookup", "Project-A", str(recipe)]),
                self.assertRaises(ValueError),
            ):
                reuse.main()

    def test_concurrent_reservations(self):
        db = {"entries": {}, "leases": {"base": {"paths": {"existing": 92 * cache.GIB}}}}

        def reserve(name, key):
            req = {"workspace": name, "paths": {key: 0}, "pending": {key: 6 * cache.GIB}}
            db["leases"][name] = req
            return cache.admit(db, req)

        with patch.object(cache, "ENABLED", False), patch.object(cache, "trim") as trim:
            self.assertTrue(reserve("first", "one"))
            self.assertFalse(reserve("second", "two"))
            self.assertTrue(reserve("third", "one"))
            self.assertEqual(cache.usage(db), 98 * cache.GIB)
            trim.assert_not_called()

    def test_unregistered_workspaces_and_symlinks(self):
        ignored = self.home / "ignored"
        candidate = ignored / "target/debug/incremental"
        candidate.mkdir(parents=True)
        (ignored / "Cargo.toml").touch()
        self.assertNotIn(str(candidate), cache.discover())
        row = {"workspace": str(ignored), "valid": True}
        self.assertEqual(
            cache.reasons({"pins": [], "leases": {}}, str(candidate), row, set()), "unregistered"
        )
        (candidate / "alias").symlink_to(self.config)
        self.assertFalse(cache.refresh(candidate, None, ignored)["valid"])
        self.assertTrue(self.config.exists())

    def test_policy(self):
        self.assertEqual(cache.LIMIT, 100 * cache.GIB)
        self.assertEqual(cache.LOW, 75 * cache.GIB)
        db = {
            "leases": {"a": {"paths": {"one": 12, "two": 4}}, "b": {"paths": {"one": 6}}},
            "entries": {},
        }
        self.assertEqual(cache.usage(db, {"two": 10}), 22)
        roots = set()
        now = time.time()
        db = {"leases": {}, "pins": [], "entries": {}}
        for name, size, hours in [
            ("latest", 65, 2),
            ("middle", 20, 7),
            ("old", 15, 14),
            ("oldest", 10, 16),
        ]:
            w = self.home / name
            roots.add(w)
            w.mkdir()
            (w / "Cargo.toml").touch()
            db["entries"][str(w / "target/debug/incremental")] = {
                "valid": True,
                "workspace": str(w),
                "cost": size * cache.GIB,
                "use": now - hours * 3600,
            }
        with (
            patch.object(cache, "REGISTERED", roots),
            patch.object(cache, "host_visible", return_value=True),
            patch.object(cache, "guarded"),
        ):
            removed, _ = cache.trim(db)
            self.assertEqual([Path(k).parents[2].name for k, _ in removed], ["oldest", "old"])
            self.assertEqual(cache.usage(db), 85 * cache.GIB)
            removed, _ = cache.trim(db, {"incoming": 16 * cache.GIB})
            self.assertEqual([why for k, why in removed], ["adaptive"])
            self.assertEqual(cache.choose(db, {"incoming": 80 * cache.GIB}), [])
            self.assertEqual(cache.choose(db, now=now + 48 * 3600)[0][1], "expired")

    def test_config_rejects_bad_values(self):
        import settings

        data = json.loads(self.config.read_text())
        for key, value in [
            ("budget_gib", 55),
            ("automatic_cleanup", "false"),
            ("minimum_hours", 14),
            ("profiles", [".."]),
        ]:
            amended = dict(data, cache=dict(data["cache"], **{key: value}))
            with (
                patch.object(settings, "read_config", return_value=(amended, set())),
                self.assertRaises((TypeError, ValueError)),
            ):
                settings.cache_config()

    def test_sweep_starts_in_preview(self):
        report = json.loads(command(self.bin / "offload-cache", "sweep"))
        self.assertFalse(report["applied"])
        self.assertEqual(report["removed"], [])

    @unittest.skipUnless(options.cargo, "pass --cargo /absolute/path/to/cargo for a real build")
    def test_real_build_and_safe_rebuild(self):
        w = self.work
        inc = w / "target/debug/incremental"
        cmd = self.bin / "offload-cargo"

        def git(*args):
            command(
                "/usr/bin/git",
                "-C",
                w,
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            )

        git("init", "-q")
        (w / "Cargo.toml").write_text(
            '[package]\nname="fixture"\nversion="0.1.0"\nedition="2021"\n'
        )
        (w / "src").mkdir()
        src = w / "src/main.rs"
        src.write_text('fn main(){println!("one");}\n')
        (w / ".gitignore").write_text("/target/\n")
        command(cmd, "build", "--offline", cwd=w)
        git("add", "--all")
        git("commit", "-qm", "fixture")
        self.assertTrue(any(inc.iterdir()))
        k = str(inc)
        with cache.ledger() as db:
            self.assertTrue(db["entries"][k]["valid"])
            self.assertEqual(db["leases"], {})
            db["entries"][k]["use"] = time.time() - 50 * 3600
        exe = w / "target/debug/fixture"
        before = exe.read_bytes()
        sentinel = w / "target/debug/preserve.dat"
        sentinel.write_text("keep")
        with (
            patch.object(cache, "open_processes", return_value=set()),
            patch.object(cache, "host_visible", return_value=True),
        ):
            cache.guarded(db, k, "expired", False)
            with self.assertRaises(cache.Hold):
                cache.guarded(db, k, "expired", True)
            cfg = json.loads(self.config.read_text())
            cfg["cache"]["automatic_cleanup"] = True
            self.config.write_text(json.dumps(cfg))
            cache.configure()
            try:
                db["pins"] = [str(w)]
                self.assertFalse(cache.choose(db))
                db["pins"] = []
                db["leases"] = {"active": {"workspace": str(w), "paths": {k: 0}}}
                self.assertFalse(cache.choose(db))
                db["leases"] = {}
                (w / "uncommitted").touch()
                with self.assertRaises(cache.Hold):
                    cache.guarded(db, k, "expired", True)
                (w / "uncommitted").unlink()
                with (
                    patch.object(cache, "open_processes", return_value={str(src)}),
                    self.assertRaises(cache.Hold),
                ):
                    cache.guarded(db, k, "expired", True)
                with (inc.parent / ".cargo-lock").open("rb") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaises(BlockingIOError):
                        cache.guarded(db, k, "expired", True)
                (inc / "unknown").touch()
                self.assertFalse(cache.refresh(inc, None, w)["valid"])
                with self.assertRaises(cache.Hold):
                    cache.guarded(db, k, "expired", True)
                (inc / "unknown").unlink()
                db["entries"][k] = cache.refresh(inc, None, w)
                db["entries"][k]["use"] = time.time() - 50 * 3600
                cache.guarded(db, k, "expired", True)
                self.assertFalse(any(inc.iterdir()))
                self.assertEqual(exe.read_bytes(), before)
                self.assertEqual(sentinel.read_text(), "keep")
            finally:
                self.config.write_text(json.dumps(self.cfg))
                cache.configure()
        src.write_text('fn main(){println!("two");}\n')
        command(cmd, "build", "--offline", cwd=w)
        self.assertTrue(any(inc.iterdir()))
        self.assertEqual(command(exe).strip(), "two")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
