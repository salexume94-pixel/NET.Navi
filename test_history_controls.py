"""Synthetic history owner-controls witness; Linux fixture, NOT native DPAPI.

Runs only against temporary, made-up data. The test-only envelope uses a random
nonce and HMAC to detect corruption, and an obscured byte payload solely to test
the absence of plaintext persistence and error paths. It is not an encryption
implementation, not a replacement for Windows DPAPI, and never enters app code.
"""
import hashlib
import hmac
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import local_history
from local_history import History, HistoryConflictError

MARKER_USER = "synthetic-user-only-39e7ca9d"
MARKER_REPLY = "synthetic-reply-only-366ff085"
FAKE_KEY = b"fixture only - not a production encryption key"
MAGIC = b"fixture-envelope-v1\0"


def fixture_dpapi(data, encrypt):
    """Authenticated test fixture only; deliberately unattached to real keys."""
    if encrypt:
        nonce = os.urandom(16)
        stream = hashlib.shake_256(FAKE_KEY + nonce).digest(len(data))
        payload = bytes(x ^ y for x, y in zip(data, stream))
        body = MAGIC + nonce + payload
        return body + hmac.digest(FAKE_KEY, body, "sha256")
    if not data.startswith(MAGIC) or len(data) < len(MAGIC) + 16 + 32:
        raise ValueError("synthetic envelope invalid")
    body, tag = data[:-32], data[-32:]
    if not hmac.compare_digest(tag, hmac.digest(FAKE_KEY, body, "sha256")):
        raise ValueError("synthetic envelope corrupted")
    nonce = body[len(MAGIC):len(MAGIC)+16]
    payload = body[len(MAGIC)+16:]
    stream = hashlib.shake_256(FAKE_KEY + nonce).digest(len(payload))
    return bytes(x ^ y for x, y in zip(payload, stream))


class StoreControls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ella-history-controls-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.private = self.root / "private"
        self.private.mkdir()
        self.path = self.private / "history.dat"
        self.store = History(self.path)
        self.mock_dpapi = patch.object(local_history, "dpapi", side_effect=fixture_dpapi)
        self.mock_dpapi.start()
        self.addCleanup(self.mock_dpapi.stop)

    def seed(self):
        self.store.append_turn(MARKER_USER, MARKER_REPLY)

    def expected(self):
        return [{"user": MARKER_USER, "assistant": MARKER_REPLY}]

    def assert_no_plaintext(self, *markers):
        for file in self.root.rglob("*"):
            if file.is_file() and not file.is_symlink():
                data = file.read_bytes()
                for sample in markers:
                    self.assertNotIn(sample.encode("utf-8"), data, str(file.name))
                    self.assertNotIn(sample.encode("utf-16le"), data, str(file.name))

    def test_snapshot_is_detached_and_revision_changes(self):
        empty, first_revision = self.store.snapshot()
        self.assertEqual(empty, [])
        self.assertEqual(first_revision, self.store.revision())
        self.seed()
        turns, revision = self.store.snapshot()
        self.assertEqual(turns, self.expected())
        self.assertNotEqual(revision, first_revision)
        self.assertEqual(revision, History(self.path).revision())
        turns[0]["assistant"] = "fake changed copy"
        self.assertEqual(self.store.snapshot()[0], self.expected())
        self.assert_no_plaintext(MARKER_USER, MARKER_REPLY)

    def test_stale_snapshot_delete_edit_clear_restore_preserve_new_turn(self):
        self.seed()
        backup = self.private / "snapshot.dpapi"
        self.store.backup(backup)
        _, stale = self.store.snapshot()
        History(self.path).append_turn("new concurrent entry", "concurrent reply")
        current = self.store.snapshot()
        stable = self.path.read_bytes()
        actions = (
            lambda: self.store.delete_turn(0, expected_revision=stale),
            lambda: self.store.edit_turn(0, "new owner edit", "edited answer", expected_revision=stale),
            lambda: self.store.clear(expected_revision=stale),
            lambda: self.store.restore(backup, expected_revision=stale),
        )
        for action in actions:
            with self.subTest(action=action):
                with self.assertRaises(HistoryConflictError):
                    action()
                self.assertEqual(self.path.read_bytes(), stable)
                self.assertEqual(self.store.snapshot(), current)
        self.assertEqual(current[0][-1], {"user": "new concurrent entry", "assistant": "concurrent reply"})

    def test_stale_index_after_retention_shift_preserves_fresh_turns(self):
        for index in range(local_history.MAX_TURNS):
            self.store.append_turn(f"fixture user {index}", f"fixture answer {index}")
        old_turns, stale = self.store.snapshot()
        self.assertEqual(old_turns[0]["user"], "fixture user 0")
        History(self.path).append_turn("new after retention", "latest response")
        stable = self.store.snapshot()
        self.assertEqual(stable[0][0]["user"], "fixture user 1")
        with self.assertRaises(HistoryConflictError):
            self.store.delete_turn(0, expected_revision=stale)
        self.assertEqual(self.store.snapshot(), stable)

    def test_confirmed_edit_delete_restore_clear(self):
        self.seed()
        backup = self.private / "valid.dpapi"
        self.store.backup(backup)
        _, current = self.store.snapshot()
        self.assertTrue(self.store.edit_turn(0, "explicit owner edit", "new response", expected_revision=current))
        turns, current = self.store.snapshot()
        self.assertEqual(turns, [{"user": "explicit owner edit", "assistant": "new response"}])
        self.assertTrue(self.store.delete_turn(0, expected_revision=current))
        self.assertEqual(self.store.snapshot()[0], [])
        self.store.restore(backup, expected_revision=self.store.revision())
        self.assertEqual(self.store.snapshot()[0], self.expected())
        self.store.clear(expected_revision=self.store.revision())
        self.assertEqual(self.store.snapshot()[0], [])
        self.assertEqual(History(backup).snapshot()[0], self.expected())

    def test_existing_backup_never_overwritten(self):
        self.seed()
        backup = self.private / "owner-backup.dpapi"
        self.store.backup(backup)
        stable = backup.read_bytes()
        self.store.append_turn("new entry", "new reply")
        with self.assertRaises(FileExistsError):
            self.store.backup(backup)
        self.assertEqual(backup.read_bytes(), stable)
        self.assertEqual(History(backup).snapshot()[0], self.expected())
        self.assertFalse(any(p.name.startswith(".ella-history-backup-") for p in self.private.iterdir()))

    def test_invalid_ciphertext_requires_explicit_valid_restore(self):
        self.seed()
        backup = self.private / "safe.dpapi"
        self.store.backup(backup)
        invalid = b"corrupt fixture - deliberately invalid"
        self.path.write_bytes(invalid)
        corrupt_revision = self.store.revision()
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.snapshot()
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.clear(expected_revision=corrupt_revision)
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.append_turn("must not overwrite", "blocked")
        self.assertEqual(self.path.read_bytes(), invalid)
        broken_backup = self.private / "bad.dpapi"
        broken_backup.write_bytes(b"broken")
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.restore(broken_backup, expected_revision=corrupt_revision)
        self.assertEqual(self.path.read_bytes(), invalid)
        self.path.write_bytes(b"changed corrupted fixture")
        with self.assertRaises(HistoryConflictError):
            self.store.restore(backup, expected_revision=corrupt_revision)
        self.assertEqual(self.path.read_bytes(), b"changed corrupted fixture")
        self.store.restore(backup, expected_revision=self.store.revision())
        self.assertEqual(self.store.snapshot()[0], self.expected())

    def test_encryption_failure_never_falls_back_to_plaintext(self):
        self.seed()
        stable = self.path.read_bytes()
        before = {p.name for p in self.private.iterdir()}
        def fail_encrypt(data, encrypt):
            if encrypt:
                raise OSError("synthetic DPAPI write failure")
            return fixture_dpapi(data, False)
        with patch.object(local_history, "dpapi", side_effect=fail_encrypt):
            with self.assertRaises(OSError):
                self.store.append_turn("sensitive write fixture", "never save clear")
            with self.assertRaises(OSError):
                self.store.backup(self.private / "new.dpapi")
        self.assertEqual(self.path.read_bytes(), stable)
        self.assertEqual({p.name for p in self.private.iterdir()}, before)
        self.assert_no_plaintext(MARKER_USER, MARKER_REPLY, "sensitive write fixture", "never save clear")

    def command(self, text, responses=(), before_answer=None):
        from history_controls import handle_history_command
        queue = iter(responses)
        prompts, out = [], []
        def answer(prompt):
            prompts.append(prompt)
            if before_answer:
                before_answer(prompt, len(prompts))
            return next(queue)
        handled = handle_history_command(
            text, self.store, self.private,
            is_sensitive=lambda value: "fixture-password" in value.casefold(),
            input_fn=answer, output_fn=out.append,
        )
        return handled, prompts, "\n".join(out)

    def test_typed_list_edit_delete_and_separate_backup(self):
        self.seed()
        handled, prompts, out = self.command("/history list")
        self.assertTrue(handled)
        self.assertEqual(prompts, [])
        self.assertIn("Turn 1", out)
        self.assertIn(MARKER_USER, out)
        self.assertIn(MARKER_REPLY, out)
        self.assertTrue(self.command("/history backup approved")[0])
        backup = self.private / "history-backups" / "approved.dat"
        self.assertTrue(backup.is_file())
        self.assertEqual(History(backup).snapshot()[0], self.expected())
        self.assertTrue(self.command("/history edit 1", ["correct owner text", "correct reply", "YES"])[0])
        self.assertEqual(self.store.snapshot()[0], [{"user": "correct owner text", "assistant": "correct reply"}])
        self.assertTrue(self.command("/history delete 1", ["YES"])[0])
        self.assertEqual(self.store.snapshot()[0], [])
        self.command("/history restore approved", ["YES"])
        self.assertEqual(self.store.snapshot()[0], self.expected())
        self.assert_no_plaintext(MARKER_USER, MARKER_REPLY, "correct owner text", "correct reply")

    def test_confirmation_cancellation_leaves_data_identical(self):
        self.seed()
        self.command("/history backup approved")
        stable = self.path.read_bytes()
        for name, prompts in (
            ("/history edit 1", ["owner text", "owner response", "no"]),
            ("/history delete 1", ["y"]),
            ("/history restore approved", [""]),
        ):
            with self.subTest(name=name):
                handled, _, out = self.command(name, prompts)
                self.assertTrue(handled)
                self.assertIn("cancel", out.casefold())
                self.assertEqual(self.path.read_bytes(), stable)

    def test_cli_stale_confirmation_is_not_retried(self):
        self.seed()
        self.command("/history backup approved")
        for command, replies in (
            ("/history edit 1", ["owner edit", "owner reply", "YES"]),
            ("/history delete 1", ["YES"]),
            ("/history restore approved", ["YES"]),
        ):
            with self.subTest(command=command):
                concurrent = f"new concurrent entry {command}"
                def write_on_confirm(prompt, count):
                    if "YES" in prompt:
                        History(self.path).append_turn(concurrent, "concurrent fixture response")
                self.command(command, replies, before_answer=write_on_confirm)
                turns = self.store.snapshot()[0]
                self.assertEqual(turns[0], self.expected()[0])
                self.assertEqual(turns[-1], {"user": concurrent, "assistant": "concurrent fixture response"})

    def test_secret_edit_rejected_and_sensitive_display_redacted(self):
        self.seed()
        stable = self.path.read_bytes()
        for replacement in ("fixture-password=not-a-real-secret", "/web should never route", "abc\x1b[2J", ""):
            with self.subTest(replacement=replacement):
                handled, prompts, out = self.command("/history edit 1", [replacement, "new reply"])
                self.assertTrue(handled)
                self.assertEqual(len(prompts), 2)
                self.assertIn("rejected", out.casefold())
                self.assertEqual(self.path.read_bytes(), stable)
                if replacement:
                    self.assertNotIn(replacement, out)
        # If an old imported local store contains a sensitive-looking synthetic
        # value, the owner list must not emit it or terminal-control characters.
        self.store.append_turn("fixture-password=old-fixture", "test output \x1b[2J")
        _, _, out = self.command("/history list")
        self.assertIn("withheld", out.casefold())
        self.assertNotIn("fixture-password=old-fixture", out)
        self.assertNotIn("\x1b", out)

    def test_nonmanagement_text_not_consumed_and_invalid_management_consumed(self):
        for text in ("ordinary typed question", "/history on", "/history off", "/historyX list"):
            self.assertFalse(self.command(text)[0])
        for text in ("/history", "/history invalid", "/history edit 0", "/history delete -1",
                     "/history edit 1 extra", "/history list extra", "/history restore"):
            self.assertTrue(self.command(text)[0])

    def test_path_names_and_backup_overwrite_rejected(self):
        self.seed()
        self.command("/history backup keep")
        folder = self.private / "history-backups"
        backup = folder / "keep.dat"
        stable_backup = backup.read_bytes()
        stable = self.path.read_bytes()
        for name in ("../escape", "..", "C:\\escape", "/absolute", "a/b", "a\\b", "foo.dat", "CON", "con", "NUL", "A:stream", "LPT1", "é", "-a", "x"*49):
            self.assertTrue(self.command("/history backup " + name)[0])
            self.assertTrue(self.command("/history restore " + name)[0])
        self.command("/history backup keep")
        self.command("/history backup KEEP")
        self.assertEqual(backup.read_bytes(), stable_backup)
        self.assertEqual(self.path.read_bytes(), stable)
        self.assertEqual({p.name for p in folder.iterdir()}, {"keep.dat"})
        self.assertFalse((self.private / "escape.dat").exists())

    @unittest.skipIf(os.name == "nt", "Synthetic POSIX symlink witness; Windows reparse test is separate")
    def test_backup_directory_symlink_escape_rejected(self):
        self.seed()
        outside = self.root / "outside"
        outside.mkdir()
        backdoor = self.private / "history-backups"
        backdoor.symlink_to(outside, target_is_directory=True)
        external = outside / "external.dat"
        self.store.backup(external)
        stable = self.path.read_bytes()
        self.command("/history backup escape")
        self.command("/history restore external", ["YES"])
        self.assertEqual({p.name for p in outside.iterdir()}, {"external.dat"})
        self.assertEqual(self.path.read_bytes(), stable)

    @unittest.skipIf(os.name == "nt", "Synthetic POSIX symlink witness; Windows reparse test is separate")
    def test_restore_and_backup_destination_symlink_rejected(self):
        self.seed()
        folder = self.private / "history-backups"
        folder.mkdir()
        outside = self.root / "outside.dat"
        self.store.backup(outside)
        stable_outside = outside.read_bytes()
        stable = self.path.read_bytes()
        (folder / "link.dat").symlink_to(outside)
        self.command("/history restore link", ["YES"])
        self.command("/history backup link")
        self.assertEqual(outside.read_bytes(), stable_outside)
        self.assertEqual(self.path.read_bytes(), stable)

    def test_restore_detects_backup_replaced_during_confirmation(self):
        self.seed()
        self.command("/history backup approved")
        self.store.append_turn("new after backup", "must retain")
        stable = self.path.read_bytes()
        replacement = self.private / "history-backups" / "replacement.dat"
        self.store.backup(replacement)
        target = self.private / "history-backups" / "approved.dat"
        def swap(prompt, count):
            if "YES" in prompt:
                os.replace(replacement, target)
        self.command("/history restore approved", ["YES"], before_answer=swap)
        self.assertEqual(self.path.read_bytes(), stable)

    def test_cli_corrupt_store_restore_requires_owner_confirmation(self):
        self.seed()
        self.command("/history backup approved")
        self.path.write_bytes(b"corrupt synthetic store")
        stable = self.path.read_bytes()
        self.command("/history list")
        self.command("/history restore approved", ["no"])
        self.assertEqual(self.path.read_bytes(), stable)
        self.command("/history restore approved", ["YES"])
        self.assertEqual(self.store.snapshot()[0], self.expected())

    def test_recall_opt_in_and_legacy_empty_marker_no_retro_import(self):
        consent = self.private / "history-enabled"
        self.seed()
        self.assertEqual(self.store.recall_state(consent), (False, [], None))
        consent.touch()  # old product's empty opt-in marker
        enabled, messages, token = self.store.recall_state(consent)
        self.assertTrue(enabled)
        self.assertEqual(messages, self.store.messages())
        self.assertIsInstance(token, str)
        self.assertTrue(self.store.append_if_current(consent, token, "fresh completed", "fresh reply"))
        self.assertEqual(self.store.recall_state(consent)[1], self.store.messages())
        self.assertEqual(self.store.recall_state(consent)[1][-2]["content"], "fresh completed")
        self.assert_no_plaintext(MARKER_USER, MARKER_REPLY, "fresh completed", "fresh reply")

    def test_recall_disabled_never_decrypts_or_persists(self):
        consent = self.private / "history-enabled"
        self.path.write_bytes(b"corrupt fixture not meant for disabled read")
        stable = self.path.read_bytes()
        with patch.object(local_history, "dpapi", side_effect=AssertionError("disabled must not decrypt")):
            self.assertEqual(self.store.recall_state(consent), (False, [], None))
            self.assertFalse(self.store.append_if_current(consent, "obsolete token", "late user", "late reply"))
            self.assertEqual(self.store.set_recall(consent, False), (False, [], None))
        self.assertEqual(self.path.read_bytes(), stable)
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.set_recall(consent, True)
        self.assertFalse(consent.exists())
        self.assertEqual(self.path.read_bytes(), stable)

    def test_off_on_rotation_invalidates_inflight_token_even_without_history_change(self):
        consent = self.private / "history-enabled"
        self.seed()
        enabled, messages, before = self.store.set_recall(consent, True)
        self.assertTrue(enabled)
        self.assertEqual(messages, self.store.messages())
        original = self.path.read_bytes()
        nonce_before = consent.read_bytes()
        other = History(self.path)
        self.assertEqual(other.set_recall(consent, False), (False, [], None))
        self.assertFalse(self.store.append_if_current(consent, before, "late reply user", "late reply"))
        enabled, messages, after = other.set_recall(consent, True)
        self.assertTrue(enabled)
        self.assertNotEqual(before, after)
        self.assertNotEqual(nonce_before, consent.read_bytes())
        self.assertFalse(self.store.append_if_current(consent, before, "late reply user", "late reply"))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(self.store.append_if_current(consent, after, "fresh completed chat", "new valid answer"))
        self.assertFalse(self.store.append_if_current(consent, after, "duplicate completed chat", "duplicate answer"))
        self.assertEqual(self.store.snapshot()[0][-1]["user"], "fresh completed chat")

    def test_inflight_completion_loses_race_after_clear_edit_delete_restore_append(self):
        consent = self.private / "history-enabled"
        self.seed()
        backup = self.private / "owner.dpapi"
        self.store.backup(backup)
        self.store.set_recall(consent, True)
        other = History(self.path)
        actions = (
            lambda rev: other.clear(expected_revision=rev),
            lambda rev: other.edit_turn(0, "owner revised user", "owner revised answer", expected_revision=rev),
            lambda rev: other.delete_turn(0, expected_revision=rev),
            lambda rev: other.restore(backup, expected_revision=rev),
            lambda rev: other.append_turn("other session new", "other session reply"),
        )
        for number, action in enumerate(actions):
            with self.subTest(action=number):
                # Reset to a known entry so index-based actions remain valid.
                other.restore(backup, expected_revision=other.revision())
                enabled, messages, request = self.store.recall_state(consent)
                self.assertTrue(enabled)
                self.assertEqual(messages[0]["content"], MARKER_USER)
                action(other.revision())
                old_bytes = self.path.read_bytes()
                current = other.recall_state(consent)
                self.assertNotEqual(request, current[2])
                self.assertFalse(self.store.append_if_current(consent, request,
                    "outstanding completion user", "outstanding completion reply"))
                self.assertEqual(self.path.read_bytes(), old_bytes)
                self.assertEqual(other.recall_state(consent), current)

    def test_malformed_marker_does_not_enable_or_overwrite_history(self):
        consent = self.private / "history-enabled"
        self.seed()
        stable = self.path.read_bytes()
        malformed = b"not a recognized enabled marker"
        consent.write_bytes(malformed)
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.recall_state(consent)
        # Cannot persist without a valid session token.
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.store.append_if_current(consent, "invalid session token", "no write", "no reply")
        self.assertEqual(self.path.read_bytes(), stable)
        self.assertEqual(consent.read_bytes(), malformed)
        self.assertEqual(self.store.set_recall(consent, False), (False, [], None))
        self.assertFalse(consent.exists())


    def test_backup_revision_couples_exact_confirmed_ciphertext_to_restore(self):
        self.seed()
        target = self.private / "target.dat"
        self.store.backup(target)
        token = self.store.backup_revision(target)
        self.store.append_turn("later fixture entry", "later fixture reply")
        replacement = self.private / "replacement.dat"
        self.store.backup(replacement)
        active = self.store.revision()
        stable = self.path.read_bytes()
        # A valid, different encrypted backup arriving after owner confirmation
        # cannot be substituted even when the active revision is still current.
        os.replace(replacement, target)
        with self.assertRaises(HistoryConflictError):
            self.store.restore(target, expected_revision=active, expected_backup_revision=token)
        self.assertEqual(self.path.read_bytes(), stable)
        self.store.restore(target, expected_revision=active, expected_backup_revision=self.store.backup_revision(target))
        self.assertEqual(self.store.snapshot()[0][-1]["user"], "later fixture entry")

    def test_cli_final_backup_substitution_detected_by_store_revision(self):
        self.seed()
        self.command("/history backup approved")
        self.store.append_turn("later fixture entry", "later fixture reply")
        before = self.path.read_bytes()
        target = self.private / "history-backups" / "approved.dat"
        replacement = self.private / "history-backups" / "replacement.dat"
        self.store.backup(replacement)
        actual_restore = self.store.restore
        def substitute_after_final_path_check(source, **kwargs):
            self.assertIn("expected_backup_revision", kwargs)
            os.replace(replacement, target)
            return actual_restore(source, **kwargs)
        with patch.object(self.store, "restore", side_effect=substitute_after_final_path_check) as called:
            handled, prompts, output = self.command("/history restore approved", ["YES"])
        self.assertTrue(handled)
        called.assert_called_once()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("restored", output.casefold())


if __name__ == "__main__":
    unittest.main(verbosity=2)
