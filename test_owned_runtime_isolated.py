"""Windows Task 03 synthetic witness; no models, no production paths, no image-wide kills.

Copy beside inference_runtime.py (and its helper) in a temporary directory.
Run: python -B test_owned_runtime_isolated.py
"""
import ctypes
import csv
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SYNTHETIC_SERVER = r'''
import http.server, sys, time
from pathlib import Path
print("synthetic-child-output", flush=True)
if sys.argv[2] == "early-exit":
    deadline = time.monotonic() + 15
    while not (Path(sys.argv[3]) / "ack").exists() and time.monotonic() < deadline:
        time.sleep(.05)
    raise SystemExit(17)
if sys.argv[2] in ("timeout", "startup-crash"):
    time.sleep(120)
    raise SystemExit(0)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
    def log_message(self, *args):
        pass
server = http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler)
server.timeout = .5
end = time.monotonic() + 120
while time.monotonic() < end:
    server.handle_request()
server.server_close()
'''


def wait_file(path, proc, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        if proc.poll() is not None:
            raise AssertionError(f"runner exited prematurely: {proc.returncode}")
        time.sleep(.05)
    raise AssertionError("runner did not publish owned child witness")


def process_handle(pid):
    # Retain identity via the handle; never terminate a process by an unverified PID.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # ERROR_INVALID_PARAMETER: PID no longer exists.
            return kernel, None
        raise ctypes.WinError(ctypes.get_last_error())
    return kernel, handle


def runner(root, mode):
    import inference_runtime as rt
    root = Path(root)
    rt.BASE = root
    rt.LOCK = root / '.inference.lock'
    rt.ENGINE = Path(sys.executable)
    model = root / 'synthetic-model.placeholder'
    model.touch()
    if mode == 'duplicate':
        try:
            with rt.inference_lock():
                raise AssertionError('duplicate acquired lock')
        except RuntimeError as exc:
            if 'inference session is active' not in str(exc):
                raise
            return
    # Synthetic children are Python only. Isolate the one exact census in this
    # child test process; production runtime and actual server stay untouched.
    original_check_output = rt.subprocess.check_output
    census = ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/FO", "CSV", "/NH"]
    def scoped_census(cmd, *args, **kwargs):
        if cmd == census:
            return 'INFO: No tasks are running which match the specified criteria.'
        return original_check_output(cmd, *args, **kwargs)
    rt.subprocess.check_output = scoped_census
    original_spawn = rt.spawn_owned
    original_wait = rt.wait_ready

    def spawn(cmd, *args, **kwargs):
        port = cmd[cmd.index('--port')+1]
        child = original_spawn([sys.executable, '-u', '-c', SYNTHETIC_SERVER, port, mode, str(root)], *args, **kwargs)
        # Write atomic witness immediately after the actual owned spawn.
        witness = root / 'witness.json'
        temp = root / 'witness.tmp'
        temp.write_text(json.dumps({'pid': child.pid}), encoding='utf-8')
        os.replace(temp, witness)
        deadline = time.monotonic() + 10
        while not (root / 'ack').exists():
            if time.monotonic() > deadline:
                child.close()
                raise TimeoutError('QA parent never acknowledged witness')
            time.sleep(.05)
        return child

    rt.spawn_owned = spawn
    if mode == 'timeout':
        rt.wait_ready = lambda proc, base, *args, **kwargs: original_wait(proc, base, cap=1.5)
    try:
        with (root / 'child.log').open('wb') as output, rt.launch_server(model, output=output):
            (root / 'ready').touch()
            if mode == 'interrupt':
                raise KeyboardInterrupt
            if mode == 'crash':
                time.sleep(120)
            if mode == 'timeout':
                raise AssertionError('unready synthetic server accepted')
    except KeyboardInterrupt:
        if mode != 'interrupt':
            raise
    except TimeoutError as exc:
        if mode != 'timeout' or str(exc) != 'Inference server startup timed out.':
            raise
    except RuntimeError as exc:
        if mode != 'early-exit' or str(exc) != 'Inference server exited during startup.':
            raise
    else:
        if mode in ('interrupt', 'timeout', 'early-exit'):
            raise AssertionError(f'{mode}: expected exception')


@unittest.skipUnless(os.name == 'nt', 'Native Windows Job Object evidence requires Windows')
class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ella-task03-synthetic-')
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
        self.addCleanup(self.stop, self.unrelated)

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()  # exact subprocess created by this test only
            proc.wait(timeout=10)

    def start(self, mode):
        for file in ('witness.json', 'witness.tmp', 'ready', 'ack'):
            (self.root/file).unlink(missing_ok=True)
        proc = subprocess.Popen([sys.executable, '-B', __file__, '--runner', str(self.root), mode])
        self.addCleanup(self.stop, proc)
        witness = wait_file(self.root / 'witness.json', proc)
        kernel, handle = process_handle(witness['pid'])
        if handle:
            self.addCleanup(kernel.CloseHandle, handle)
        self.assertIsNotNone(handle, 'child exited before witness identity was retained')
        (self.root / 'ack').touch()
        return proc, kernel, handle

    def assert_dead(self, kernel, handle):
        if handle:
            self.assertEqual(kernel.WaitForSingleObject(handle, 10000), 0, 'owned process survived')
        self.assertIsNone(self.unrelated.poll(), 'unrelated synthetic Python process was terminated')

    def finish(self, mode):
        proc, kernel, handle = self.start(mode)
        self.assertEqual(proc.wait(timeout=20), 0)
        self.assert_dead(kernel, handle)
        self.assertEqual((self.root / 'ready').exists(), mode not in ('timeout', 'early-exit'))
        self.assertIn(b'synthetic-child-output', (self.root / 'child.log').read_bytes())

    def test_real_census_rejects_existing_server_without_mutation(self):
        # No fake census here. Guard must reject before spawn, and we never
        # terminate or connect to the existing user's process.
        import inference_runtime as rt
        from unittest.mock import patch
        cmd = ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/FO", "CSV", "/NH"]
        result = subprocess.check_output(cmd, text=True, errors='replace')
        pids = [int(row[1]) for row in csv.reader(result.splitlines())
                if len(row) > 1 and row[0].lower() == 'llama-server.exe']
        if not pids:
            self.skipTest('No real llama-server currently running; guard witness unavailable')
        handles = []
        for pid in pids:
            kernel, handle = process_handle(pid)
            if handle:
                self.addCleanup(kernel.CloseHandle, handle)
                handles.append((kernel, handle))
        self.assertTrue(handles, 'Existing real server disappeared before test')
        model = self.root / 'placeholder'
        model.touch()
        with patch.multiple(rt, BASE=self.root, LOCK=self.root / '.inference.lock',
                            ENGINE=Path(sys.executable)), patch.object(rt, 'spawn_owned',
                            side_effect=AssertionError('guard attempted production spawn')) as spawner:
            with self.assertRaisesRegex(RuntimeError, 'An existing llama-server process was detected'):
                with rt.launch_server(model):
                    self.fail('Existing server was not rejected')
            spawner.assert_not_called()
        for kernel, handle in handles:
            self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258,
                             'Existing real process did not survive witness')

    def test_normal_closes_child(self):
        self.finish('normal')

    def test_exception_closes_child(self):
        self.finish('interrupt')

    def test_startup_timeout_closes_child(self):
        self.finish('timeout')
        self.finish('normal')

    def test_early_exit_closes_child_and_restart(self):
        self.finish('early-exit')
        self.finish('normal')

    def test_startup_crash_and_restart(self):
        proc, kernel, handle = self.start('startup-crash')
        self.assertFalse((self.root / 'ready').exists())
        self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
        proc.kill()
        proc.wait(timeout=10)
        self.assert_dead(kernel, handle)
        self.finish('normal')

    def test_owner_crash_duplicate_rejection_and_restart(self):
        proc, kernel, handle = self.start('crash')
        self.assertIsNotNone(handle)
        deadline = time.monotonic() + 15
        while not (self.root / 'ready').exists() and time.monotonic() < deadline:
            self.assertIsNone(proc.poll())
            time.sleep(.05)
        self.assertTrue((self.root / 'ready').exists(), 'crash runner never reached healthy state')
        self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258, 'owned child not alive before termination')
        dup = subprocess.run([sys.executable, '-B', __file__, '--runner', str(self.root), 'duplicate'], timeout=10)
        self.assertEqual(dup.returncode, 0)
        self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258, 'duplicate attempt disturbed child')
        proc.kill()  # exact isolated runner handle, never generic process name
        proc.wait(timeout=10)
        self.assert_dead(kernel, handle)
        self.finish('normal')


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--runner':
        runner(sys.argv[2], sys.argv[3])
    else:
        unittest.main(verbosity=2)
