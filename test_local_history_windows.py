"""Native Windows DPAPI history witness, using exclusively synthetic private data.
Copy alongside local_history.py and local_memory.py, run python -B test_local_history_windows.py.
No live app, model, credentials, or real user history read.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SAMPLE_USER = "synthetic-secret-user-f78f9b56-élève"
SAMPLE_REPLY = "synthetic-secret-reply-9ccc684d-明るい"


def writer(path, gate, index):
    from local_history import History
    deadline = time.monotonic() + 15
    while not Path(gate).exists():
        if time.monotonic() > deadline:
            raise TimeoutError("QA start gate not released")
        time.sleep(.015)
    store = History(path)
    for i in range(2):
        store.append_turn(f"synthetic concurrent {index}:{i}", f"response {index}:{i}")


def verify_restart(path):
    from local_history import History
    expected = [{"role": "user", "content": SAMPLE_USER},
                {"role": "assistant", "content": SAMPLE_REPLY}]
    if History(path).messages() != expected:
        raise AssertionError("Fresh process failed to restore exact synthetic turn")


@unittest.skipUnless(os.name == "nt", "Native DPAPI witness requires Windows")
class HistoryWindows(unittest.TestCase):
    def setUp(self):
        from local_history import History
        from local_memory import dpapi
        import local_history
        self.History = History
        self.dpapi = dpapi
        self.module = local_history
        self.temp = tempfile.TemporaryDirectory(prefix="ella-task04-synthetic-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "conversation.dpapi"

    def expected(self, user=SAMPLE_USER, reply=SAMPLE_REPLY):
        return [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]

    def seeded(self):
        h = self.History(self.path)
        h.append_turn(SAMPLE_USER, SAMPLE_REPLY)
        return h

    def assert_no_plaintext(self, *markers):
        for path in self.root.rglob('*'):
            if path.is_file():
                data = path.read_bytes()
                for marker in markers:
                    for encoding in ('utf-8', 'utf-16le'):
                        self.assertNotIn(marker.encode(encoding), data, f"Plaintext {encoding} in {path.name}")

    def test_same_account_dpapi_and_fresh_process_restart(self):
        h = self.seeded()
        self.assertEqual(h.messages(), self.expected())
        self.assertEqual(self.History(self.path).messages(), self.expected())
        # Actual native DPAPI decrypt on current account, not a mock.
        raw = self.path.read_bytes()
        document = json.loads(self.dpapi(raw, False).decode('utf-8'))
        self.assertEqual(document, {"version": 1, "turns": [{"user": SAMPLE_USER, "assistant": SAMPLE_REPLY}]})
        result = subprocess.run([sys.executable, '-B', __file__, '--restart', str(self.path)], timeout=15)
        self.assertEqual(result.returncode, 0)
        self.assert_no_plaintext(SAMPLE_USER, SAMPLE_REPLY)

    def test_delete_and_clear_survive_reopen(self):
        h = self.seeded()
        h.append_turn("second synthetic turn", "second reply")
        self.assertTrue(h.delete_turn(0))
        self.assertEqual(self.History(self.path).messages(), self.expected("second synthetic turn", "second reply"))
        self.assertFalse(h.delete_turn(999))
        h.clear()
        self.assertEqual(self.History(self.path).messages(), [])
        self.assert_no_plaintext(SAMPLE_USER, SAMPLE_REPLY, "second synthetic turn", "second reply")
        # Same object and new process both see cleared state; this is logical
        # deletion, not a guarantee of physical disk remanence/backup erasure.
        self.assertEqual(h.messages(), [])

    def test_corruption_is_not_silently_replaced(self):
        self.seeded()
        invalid = b'not a DPAPI ciphertext - synthetic QA corruption'
        self.path.write_bytes(invalid)
        with self.assertRaises((OSError, ValueError, RuntimeError)):
            self.History(self.path).messages()
        self.assertEqual(self.path.read_bytes(), invalid)
        with self.assertRaises((OSError, ValueError, RuntimeError)):
            self.History(self.path).append_turn('attempted overwrite', 'must fail closed')
        self.assertEqual(self.path.read_bytes(), invalid)

    def test_backup_restore_and_corrupt_restore_fail_closed(self):
        h = self.seeded()
        backup = self.root / 'backup.dpapi'
        h.backup(backup)
        self.assertTrue(backup.is_file())
        self.assertEqual(self.History(backup).messages(), self.expected())
        h.clear()
        self.assertEqual(h.messages(), [])
        h.restore(backup)
        self.assertEqual(self.History(self.path).messages(), self.expected())
        stable = self.path.read_bytes()
        broken = self.root / 'broken.dpapi'
        broken.write_bytes(b'invalid encrypted backup')
        with self.assertRaises((OSError, ValueError, RuntimeError)):
            h.restore(broken)
        self.assertEqual(self.path.read_bytes(), stable)
        self.assertEqual(h.messages(), self.expected())
        self.assert_no_plaintext(SAMPLE_USER, SAMPLE_REPLY)

    def test_atomic_replace_error_preserves_original(self):
        h = self.seeded()
        stable = self.path.read_bytes()
        files_before = {p.name for p in self.root.iterdir()}
        # Fault only the final atomic replacement, after encryption and temp write.
        with patch.object(self.module.os, 'replace', side_effect=PermissionError('synthetic atomic replacement failure')):
            with self.assertRaises(PermissionError):
                h.append_turn('uncommitted synthetic secret', 'uncommitted reply')
        self.assertEqual(self.path.read_bytes(), stable)
        self.assertEqual(h.messages(), self.expected())
        self.assertEqual(self.History(self.path).messages(), self.expected())
        self.assertEqual({p.name for p in self.root.iterdir()}, files_before)
        self.assert_no_plaintext(SAMPLE_USER, SAMPLE_REPLY, 'uncommitted synthetic secret')
        h.append_turn('recovery user', 'recovery reply')
        self.assertEqual(len(h.messages()), 4)

    def test_concurrent_writers_do_not_lose_updates(self):
        gate = self.root / 'go.marker'
        processes = []
        try:
            for index in range(4):
                processes.append(subprocess.Popen([sys.executable, '-B', __file__, '--writer',
                                                   str(self.path), str(gate), str(index)]))
            gate.touch()
            for child in processes:
                self.assertEqual(child.wait(timeout=25), 0)
            messages = self.History(self.path).messages()
            expected = {(f'synthetic concurrent {i}:{j}', f'response {i}:{j}') for i in range(4) for j in range(2)}
            self.assertEqual(len(messages), 16)
            pairs = set()
            for user, reply in zip(messages[::2], messages[1::2]):
                self.assertEqual((user['role'], reply['role']), ('user', 'assistant'))
                pairs.add((user['content'], reply['content']))
            self.assertEqual(pairs, expected)
            self.assert_no_plaintext(*(user for user, reply in expected))
        finally:
            for child in processes:
                if child.poll() is None:
                    child.kill()  # Only owned synthetic writer process, retained handle.
                    child.wait(timeout=5)

    def test_bounded_history_keeps_complete_latest_turns(self):
        h = self.History(self.path)
        for index in range(15):
            h.append_turn(f'user turn {index}', f'assistant turn {index}')
        expected = []
        for index in range(3, 15):
            expected.extend(self.expected(f'user turn {index}', f'assistant turn {index}'))
        self.assertEqual(self.History(self.path).messages(), expected)


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == '--writer':
        writer(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    elif len(sys.argv) == 3 and sys.argv[1] == '--restart':
        verify_restart(sys.argv[2])
    else:
        unittest.main(verbosity=2)
