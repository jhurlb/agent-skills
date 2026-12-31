"""Offline tests for the observer. Optional large run uses only our own child."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import resource
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
obs = runpy.run_path(str(ROOT / "inspector/observer.py"))["answer"].__globals__
direct = runpy.run_path(str(ROOT / "lib/offload_processes.py"))["paths"].__globals__
setup = runpy.run_path(str(ROOT / "inspector/setup.py"))


def stress(count):
    """Keep a real busy handle after many unrelated ones. Never touch a real workspace."""
    limit = 96 * 1024 ** 2
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = min(x for x in (limit, soft, hard) if x != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (cap, hard))
    if not 1 <= count <= 500000 or resource.getrlimit(resource.RLIMIT_NOFILE)[0] < count + 64:
        raise ValueError("Use 1..500000 handles and allow 64 spare descriptors")
    program = """
import os, sys
fd = os.open('/dev/null', os.O_RDONLY)
for i in range(int(sys.argv[1])):
    os.dup(fd)
late = os.open(sys.argv[2], os.O_RDONLY | os.O_DIRECTORY)
print(late, flush=True)
sys.stdin.readline()
os.close(late)
print('closed', flush=True)
sys.stdin.readline()
"""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "protected"
        target.mkdir()
        proc = Path("/proc")
        with subprocess.Popen([sys.executable, "-ISB", "-c", program, str(count), target],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            try:
                late = int(child.stdout.readline())
                if late < count:
                    raise AssertionError("Busy handle should be last")
                parent = proc / str(child.pid)
                for label, top, expected in (("probe", None, False), ("busy", target, True),
                                             ("idle", target, False)):
                    if label == "idle":
                        child.stdin.write("close\n")
                        child.stdin.flush()
                        if child.stdout.readline().strip() != "closed":
                            raise AssertionError("Child did not release test directory")
                    before = time.monotonic()
                    result = obs["process_busy"](parent, os.fsencode(top) if top else None)
                    elapsed = time.monotonic() - before
                    if result != expected:
                        raise AssertionError(label)
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
                    print(f"{label}: {count} handles, {elapsed:.3f}s, peak {peak:.1f} MiB RSS", flush=True)
            finally:
                child.stdin.close()
                child.wait(timeout=10)
            if child.returncode:
                raise AssertionError("Child failed")


class Observer(unittest.TestCase):
    def test_busy_last_under_limit(self):
        count = min(16000, resource.getrlimit(resource.RLIMIT_NOFILE)[0] - 64)
        subprocess.run([sys.executable, "-IB", __file__, "--stress", str(count)],
                       check=True, timeout=45)

    def test_update_rejects_foreign_files_and_missing_review_policy(self):
        uid = os.getuid()
        observer = Path(f"/usr/local/lib/offload-inspect-{uid}.py")
        test = setup["upgrade"]
        with patch.dict(test.__globals__, trusted=lambda p: True):
            with patch.object(Path, "read_bytes", return_value=b"unknown observer"):
                self.assertFalse(test(observer, uid, Path("/mnt/example")))
            with patch.object(Path, "read_bytes", return_value=b"older"), patch.dict(
                    test.__globals__, PREVIOUS=hashlib.sha256(b"older").hexdigest()):
                self.assertFalse(test(observer, uid, None))
                self.assertTrue(test(observer, uid, Path("/mnt/example")))
                self.assertFalse(test(observer.with_suffix(".scope"), uid, Path("/mnt/example")))

    def test_atomic_update_refuses_policy_change(self):
        update = setup["replace_observer"]
        with tempfile.TemporaryDirectory() as d:
            observer = Path(d)/"observer.py"
            observer.write_bytes(b"old")
            policy = Path(d)/"policy"
            policy.write_bytes(b"original")
            calls = []
            def fake_run(args, **kw):
                calls.append(args[1])
                if args[1] == "/usr/bin/install":
                    args[-1].write_bytes(b"new")
                    policy.write_bytes(b"changed")
                else:
                    self.fail("An unexpected policy change must block replacement")
            with patch.object(subprocess,"run",fake_run), patch.dict(
                    update.__globals__, trusted=lambda p: True, upgrade=lambda *args: True):
                with self.assertRaises(ValueError):
                    update(None, observer, b"new", os.getuid(), None, {policy:b"original"})
            self.assertEqual(observer.read_bytes(),b"old")
            self.assertEqual(calls,["/usr/bin/install"])

    def test_real_descriptor_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            top = os.fsencode(tmp)
            proc = Path("/proc") / str(os.getpid())
            fd = os.open(tmp, os.O_DIRECTORY | os.O_RDONLY)
            stack.callback(os.close, fd)
            exempt = proc / "fd" / str(fd)
            self.assertTrue(obs["process_busy"](proc, top))
            self.assertFalse(obs["process_busy"](proc, top, exempt))
            other = os.dup(fd)
            stack.callback(os.close, other)
            self.assertTrue(obs["process_busy"](proc, top, exempt))
            original = os.readlink
            for error in (PermissionError(), FileNotFoundError(), OSError("read failure")):
                def fail(item, **kw):
                    if kw and item == os.fsencode(str(other)):
                        raise error
                    return original(item, **kw)
                with patch.object(os, "readlink", fail), self.assertRaises(type(error)):
                    obs["process_busy"](proc, top, exempt)

    def test_direct_late_error_never_uses_partial_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root / str(os.getpid())
            (proc / "fd").mkdir(parents=True)
            (proc / "cwd").symlink_to(root)
            (proc / "exe").symlink_to("/usr/bin/python3")
            (proc / "fd/4").symlink_to("/job (deleted)")
            (proc / "fd/5").symlink_to("/job2")
            with patch.dict(direct, host_visible=lambda: True, Path=lambda name: root):
                self.assertEqual(direct["paths"](top="/job"), {"/job"})
                self.assertEqual(direct["paths"](top=None), set())
                self.assertEqual(direct["paths"](top="/job", exclude_fd=4), set())
                with patch.object(os, "scandir", side_effect=PermissionError()):
                    self.assertRaises(direct["IncompleteView"], direct["paths"], top=None)

    def test_disposable_cache_through_observer(self):
        # Exercise the complete cache decision, wire protocol, proc scans and
        # removal. No system service, real workspace or elevated permissions.
        suite = runpy.run_path(str(ROOT / "tests/test_inspection.py"))
        fixture = suite["Inspections"]("runTest")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root, proof = fixture.project()
        sentinel = root / "target/debug/keep"
        sentinel.write_text("preserve")
        uid = os.getuid()
        child = subprocess.Popen(["/usr/bin/sleep","30"], cwd=root)
        self.addCleanup(lambda: child.wait(timeout=5))
        self.addCleanup(lambda: child.terminate() if child.poll() is None else None)

        class Host:
            # Expose only the two fixture processes, with real /proc contents.
            def __getattr__(self, name):
                return getattr(os, name)

            def getuid(self):
                return uid + 1

            def scandir(self, directory):
                if directory == "/proc":
                    items = [Path("/proc") / str(os.getpid())]
                    if child.poll() is None:
                        items.append(Path("/proc") / str(child.pid))
                    return contextlib.nullcontext([type("Entry", (), {"name": p.name, "path": str(p)})
                                                   for p in items])
                return os.scandir(directory)

        def exchange(message, **kwargs):
            client, server = socket.socketpair()
            with client, server, patch.dict(obs, os=Host(), visible=lambda: True):
                client.sendall(message)
                client.shutdown(socket.SHUT_WR)
                reply = obs["answer"](uid, os.fsencode(root.parent), server)
                server.sendall(reply)
                server.shutdown(socket.SHUT_WR)
                return client.recv(9)

        self.assertFalse(fixture.sweep(exchange)["removed"])
        self.assertTrue(proof.exists())
        self.assertIsNone(child.poll())
        child.terminate()
        child.wait(timeout=5)
        self.assertTrue(fixture.sweep(exchange)["removed"])
        self.assertFalse(proof.exists())
        self.assertEqual(sentinel.read_text(),"preserve")

    def test_peer_and_protocol(self):
        # Real UNIX peer credentials, directory flags and /proc links. Simulate
        # only the service account and the system's mount visibility and scope.
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            scope = Path(tmp).resolve()
            top = scope / "Label/04-Review/One-Time/20260101T000000Z_Task_123456789abc"
            top.mkdir(parents=True)
            parent = Path("/proc") / str(os.getpid())
            uid = os.getuid()
            self.assertGreater(uid, 0)
            def request(data, account=uid):
                a, b = socket.socketpair()
                with a, b, patch.object(os, "getuid", return_value=uid + 1):
                    a.sendall(data)
                    a.shutdown(socket.SHUT_WR)
                    return obs["answer"](account, os.fsencode(scope), b)
            def handle(flags):
                n = os.open(top, flags | os.O_DIRECTORY | os.O_NOFOLLOW)
                stack.callback(os.close, n)
                return n
            def msg(kind, n):
                return kind + b"\0" + str(n).encode() + b"\0" + os.fsencode(top)
            def local_scan(user, pid, path, exempt=None):
                if user != uid or pid != os.getpid():
                    return b"unknown"
                if exempt is None:
                    return b"idle"
                return b"busy" if obs["process_busy"](parent, path, exempt) else b"idle"
            with patch.dict(obs, review_scope=lambda u: os.fsencode(scope), scan=local_scan):
                self.assertEqual(request(b"probe-v1"), b"ready")
                self.assertEqual(request(b"probe-v1", uid + 1), b"unknown")
                self.assertEqual(request(b"review-probe-v1\0/wrong"), b"outside")
                fd = handle(os.O_RDONLY)
                self.assertEqual(request(msg(b"workspace-v1", fd)), b"unknown")
                self.assertEqual(request(msg(b"review-v1", fd)), b"clear")
                second = handle(os.O_PATH)
                self.assertEqual(request(msg(b"review-v1", fd)), b"busy")
                self.assertEqual(request(msg(b"review-v1", second)), b"unknown")
                self.assertEqual(request(msg(b"workspace-v1", second)), b"idle")
                with patch.dict(obs, scan=lambda *a: b"unknown"):
                    self.assertEqual(request(msg(b"review-v1", fd)), b"unknown")
                    self.assertEqual(request(b"probe-v1"), b"unknown")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--stress"]:
        parser = argparse.ArgumentParser()
        parser.add_argument("--stress", type=int, required=True)
        stress(parser.parse_args().stress)
    else:
        unittest.main(verbosity=2)
