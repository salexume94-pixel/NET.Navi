"""Synthetic concurrency tests; Windows runs actual DPAPI, other OSes fake it."""
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import local_memory as memory


def fake_dpapi(data, encrypt):
    # Test double only, not encryption; inject only on non-Windows.
    if encrypt:
        return hashlib.sha256(data).digest() + bytes(x ^ 0xaa for x in data)
    plain = bytes(x ^ 0xaa for x in data[32:])
    if data[:32] != hashlib.sha256(plain).digest():
        raise ValueError("synthetic corruption")
    return plain


def setup_test_adapter():
    if os.name != "nt":
        memory.dpapi = fake_dpapi


def worker(path, label, start):
    setup_test_adapter()
    notes = memory.Notes(path)
    if not start.wait(15):
        raise RuntimeError("test barrier timed out")
    for index in range(10):
        notes.change(f"{label}-{index}", f"synthetic {label} value {index}")


class NotesTests(unittest.TestCase):
    def setUp(self):
        setup_test_adapter()
        self.temp = tempfile.TemporaryDirectory(prefix=".nora-test-")
        self.path = Path(self.temp.name) / "memory.dat"

    def tearDown(self):
        self.temp.cleanup()

    def test_interleaved_instances_refresh_and_delete(self):
        a = memory.Notes(self.path)
        b = memory.Notes(self.path)
        a.change("first", "alpha fixture")
        b.change("second", "beta fixture")
        self.assertEqual(a.items, {"first": "alpha fixture", "second": "beta fixture"})
        self.assertEqual(b.retrieve("first")[-1]["fact"], "alpha fixture")
        self.assertTrue(b.change("first", None))
        self.assertEqual(a.retrieve("first"), [])
        self.assertEqual(memory.Notes(self.path).items, {"second": "beta fixture"})

    def test_existing_format_retained(self):
        data = {"legacy": "legacy fixture"}
        self.path.write_bytes(memory.dpapi(json.dumps(data).encode("utf-8"), True))
        notes = memory.Notes(self.path)
        notes.change("fresh", "fresh fixture")
        self.assertEqual(json.loads(memory.dpapi(self.path.read_bytes(), False)),
                         {"legacy": "legacy fixture", "fresh": "fresh fixture"})

    def test_process_writes_preserved(self):
        ctx = multiprocessing.get_context("spawn")
        start = ctx.Event()
        processes = [ctx.Process(target=worker, args=(str(self.path), label, start))
                     for label in ("worker-a", "worker-b")]
        try:
            for proc in processes:
                proc.start()
            start.set()
            for proc in processes:
                proc.join(20)
                self.assertEqual(proc.exitcode, 0)
            self.assertEqual(len(memory.Notes(self.path).items), 20)
        finally:
            for proc in processes:
                if proc.pid and proc.is_alive():
                    proc.terminate()
                    proc.join(5)

    def test_corruption_does_not_overwrite(self):
        notes = memory.Notes(self.path)
        notes.change("first", "fixture")
        bad = b"corrupt"
        self.path.write_bytes(bad)
        with self.assertRaises((ValueError, OSError)):
            notes.change("second", "new fixture")
        self.assertEqual(self.path.read_bytes(), bad)

    def test_replace_failure_preserves_ciphertext(self):
        notes = memory.Notes(self.path)
        notes.change("first", "fixture")
        before = self.path.read_bytes()
        with patch.object(memory.os, "replace", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                notes.change("second", "new fixture")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(notes.items, {"first": "fixture"})
        self.assertEqual(list(self.path.parent.glob(".nora-memory-*")), [])


if __name__ == "__main__":
    print("Adapter:", "real Windows DPAPI" if os.name == "nt" else "test double (not cryptographic evidence)")
    unittest.main(verbosity=2)
