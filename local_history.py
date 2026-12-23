"""Bounded, encrypted Windows conversation history.

Only the application may append completed, non-sensitive user/assistant chat
turns. The model receives reference context, never a write/delete/restore tool.
This store is separate from explicit notes and does not import old histories.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from local_memory import dpapi

VERSION = 1
MAX_TURNS = 12
MAX_USER = 1600
MAX_ASSISTANT = 2400
MAX_CIPHERTEXT = 512 * 1024
_CONSENT_PREFIX = b"ella-recall-v1\0"
_CONSENT_SIZE = len(_CONSENT_PREFIX) + 32


@contextmanager
def _locked(path):
    """Serialize readers and writers using a stable sidecar, not the replaced file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a+b") as handle:
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + 5
            while True:
                try:
                    handle.seek(0)
                    # Win32 byte-range locking permits locking beyond EOF.
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Conversation history is busy")
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            # Allows store transaction testing with an explicitly mocked DPAPI.
            # Without DPAPI the on-disk store still fails closed.
            import fcntl
            deadline = time.monotonic() + 5
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Conversation history is busy")
                    time.sleep(0.05)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _atomic_write(path, raw):
    """Write only encrypted history or a random consent marker, never chat plaintext."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix=".ella-history-", dir=path.parent)
    tmp = Path(filename)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_ciphertext(path, *, allow_empty=False):
    with path.open("rb") as stream:
        raw = stream.read(MAX_CIPHERTEXT + 1)
    if (not raw and not allow_empty) or len(raw) > MAX_CIPHERTEXT:
        raise ValueError("Conversation history is empty or exceeds its size limit")
    return raw


def _text(value, bound):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Conversation turns require non-empty text")
    value = value[:bound]
    if not value.strip():
        raise ValueError("Conversation text is empty within its storage bound")
    # Reject invalid Unicode instead of corrupting a stored conversation.
    value.encode("utf-8", "strict")
    return value


def _decode(raw):
    plaintext = dpapi(raw, False)
    try:
        payload = json.loads(plaintext.decode("utf-8"))
        if not isinstance(payload, dict) or set(payload) != {"version", "turns"}:
            raise ValueError
        if type(payload["version"]) is not int or payload["version"] != VERSION:
            raise ValueError
        turns = payload["turns"]
        if not isinstance(turns, list) or len(turns) > MAX_TURNS:
            raise ValueError
        for turn in turns:
            if not isinstance(turn, dict) or set(turn) != {"user", "assistant"}:
                raise ValueError
            for key, bound in (("user", MAX_USER), ("assistant", MAX_ASSISTANT)):
                value = turn[key]
                if _text(value, bound) != value:
                    raise ValueError
        return turns
    except (UnicodeError, ValueError, TypeError) as exc:
        raise ValueError("Conversation history is malformed or unsupported; left untouched") from exc


def _encode(turns):
    plaintext = json.dumps({"version": VERSION, "turns": turns},
                           ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    raw = dpapi(plaintext, True)
    if not raw or len(raw) > MAX_CIPHERTEXT:
        raise ValueError("Encrypted conversation history exceeds its size limit")
    return raw


class HistoryConflictError(RuntimeError):
    """An owner action was based on a history revision that is no longer current."""


def _revision_token(raw):
    """Opaque ciphertext digest: distinguish missing and empty/corrupt files.

    A token is an optimistic concurrency check, not an authorization credential.
    Never hash plaintext or persist the token alongside conversation history.
    """
    marker = b"ella-history-revision-v1\0"
    if raw is None:
        return hashlib.sha256(marker + b"missing").hexdigest()
    return hashlib.sha256(marker + b"present\0" + raw).hexdigest()


def _require_revision(raw, expected_revision, *, backup=False):
    if expected_revision is not None and (
        not isinstance(expected_revision, str)
        or expected_revision != _revision_token(raw)
    ):
        subject = "Encrypted backup" if backup else "Conversation history"
        raise HistoryConflictError(f"{subject} changed; refresh and confirm the action again")


def _read_consent(path):
    """Read an absent, legacy empty, or validated nonce marker under store lock."""
    try:
        with Path(path).open("rb") as stream:
            marker = stream.read(_CONSENT_SIZE + 1)
    except FileNotFoundError:
        return None
    # Older versions explicitly opted in by touching an empty marker.
    if marker == b"":
        return marker
    if len(marker) != _CONSENT_SIZE or not marker.startswith(_CONSENT_PREFIX):
        raise ValueError("Conversation recall consent marker is malformed; left untouched")
    return marker


def _session_token(raw, marker):
    """Bind both the current encrypted store and explicit recall generation."""
    return hashlib.sha256(
        b"ella-recall-session-v1\0" + _revision_token(raw).encode("ascii") +
        b"\0" + marker
    ).hexdigest()


def _messages_from_turns(turns):
    return [{"role": role, "content": turn[role]}
            for turn in turns for role in ("user", "assistant")]


class History:
    """A private per-account store. Read fresh under lock before modifying.

    Keeps the most recent 12 completed turns. Clear/delete remove from active
    history, not pre-existing external backups or filesystem recovery media.
    Backup/restore must be distinct explicit application actions; DPAPI backup
    remains bound to the Windows account and machine's available DPAPI keys.
    """

    def __init__(self, path):
        self.path = Path(path)

    def _read_raw(self):
        """Read bounded raw bytes under the caller's lock; None means absent."""
        try:
            return _read_ciphertext(self.path, allow_empty=True)
        except FileNotFoundError:
            return None

    @staticmethod
    def _turns(raw):
        if raw is None:
            return []
        if not raw:
            raise ValueError("Conversation history is empty or exceeds its size limit")
        return _decode(raw)

    def _read(self, expected_revision=None):
        raw = self._read_raw()
        _require_revision(raw, expected_revision)
        return self._turns(raw)

    def snapshot(self):
        """Return decrypted turn pairs and the matching opaque revision.

        Both are derived from the same bounded ciphertext read under the lock.
        Index-based owner actions must pass that revision back after confirmation.
        """
        with _locked(self.path):
            raw = self._read_raw()
            return self._turns(raw), _revision_token(raw)

    def revision(self):
        """Fingerprint bounded ciphertext, without decrypting or modifying it.

        For explicit, owner-confirmed recovery only: a malformed/empty current
        store can be identified without decoding it. Oversized files fail closed.
        """
        with _locked(self.path):
            return _revision_token(self._read_raw())

    def messages(self):
        with _locked(self.path):
            turns = self._read()
        return _messages_from_turns(turns)

    def recall_state(self, consent_path):
        """Load consent and current reference messages as a single transaction.

        A disabled session never reads or decrypts persisted conversation history.
        The returned token must be presented if an in-flight reply is later saved.
        """
        with _locked(self.path):
            marker = _read_consent(consent_path)
            if marker is None:
                return False, [], None
            raw = self._read_raw()
            return True, _messages_from_turns(self._turns(raw)), _session_token(raw, marker)

    def readback(self, consent_path, render):
        """Render a bounded explicit owner recall with consent held under lock.

        The internal render callback must only assemble/display text and must
        not reenter this store, prompt for input, or invoke a model.
        """
        with _locked(self.path):
            marker = _read_consent(consent_path)
            if marker is None:
                return False
            render(self._turns(self._read_raw()))
            return True

    def display_if_current(self, consent_path, session_revision, render):
        """Display buffered model output only while exact consent/revision match."""
        with _locked(self.path):
            marker = _read_consent(consent_path)
            if marker is None or not isinstance(session_revision,str):
                return False
            if session_revision != _session_token(self._read_raw(),marker):
                return False
            render()
            return True

    def set_recall(self, consent_path, enabled):
        """Explicit owner action, synchronized with in-flight history appends.

        Enable validates existing encrypted history before replacing the marker
        with a fresh random nonce. Disable needs no history decryption.
        """
        if type(enabled) is not bool:
            raise ValueError("Recall setting must be a boolean")
        consent_path = Path(consent_path)
        with _locked(self.path):
            if not enabled:
                consent_path.unlink(missing_ok=True)
                return False, [], None
            raw = self._read_raw()
            turns = self._turns(raw)
            marker = _CONSENT_PREFIX + os.urandom(32)
            _atomic_write(consent_path, marker)
            return True, _messages_from_turns(turns), _session_token(raw, marker)

    def append_if_current(self, consent_path, session_revision, user, assistant):
        """Persist a completed turn only while its consent and history are current.

        A change by another session (append, edit, erase, restore, or off/on)
        invalidates the old token. Never import a stale session into new history.
        Return the exact post-write session token on success, False otherwise.
        """
        with _locked(self.path):
            marker = _read_consent(consent_path)
            if marker is None or not isinstance(session_revision, str):
                return False
            raw = self._read_raw()
            if session_revision != _session_token(raw, marker):
                return False
            turns = self._turns(raw)
            turn = {"user": _text(user, MAX_USER),
                    "assistant": _text(assistant, MAX_ASSISTANT)}
            replacement = _encode((turns + [turn])[-MAX_TURNS:])
            _atomic_write(self.path, replacement)
            return _session_token(replacement, marker)

    def append_turn(self, user, assistant):
        turn = {"user": _text(user, MAX_USER),
                "assistant": _text(assistant, MAX_ASSISTANT)}
        with _locked(self.path):
            turns = self._read()
            turns = (turns + [turn])[-MAX_TURNS:]
            _atomic_write(self.path, _encode(turns))

    def clear(self, *, expected_revision=None):
        with _locked(self.path):
            self._read(expected_revision)  # Never silently clear an unreadable/unknown-version store.
            _atomic_write(self.path, _encode([]))

    def delete_turn(self, index, *, expected_revision=None):
        if type(index) is not int or index < 0:
            raise ValueError("Conversation turn index must be a nonnegative integer")
        with _locked(self.path):
            turns = self._read(expected_revision)
            if index >= len(turns):
                return False
            del turns[index]
            _atomic_write(self.path, _encode(turns))
            return True

    def edit_turn(self, index, user, assistant, *, expected_revision=None):
        """Replace a pair through an explicit owner action, not model output."""
        if type(index) is not int or index < 0:
            raise ValueError("Conversation turn index must be a nonnegative integer")
        replacement = {"user": _text(user, MAX_USER),
                       "assistant": _text(assistant, MAX_ASSISTANT)}
        with _locked(self.path):
            turns = self._read(expected_revision)
            if index >= len(turns):
                return False
            turns[index] = replacement
            _atomic_write(self.path, _encode(turns))
            return True

    def backup(self, destination):
        """Create a new encrypted backup, never overwrite another file."""
        destination = Path(destination)
        with _locked(self.path):
            turns = self._read()
            raw = _encode(turns)
            destination.parent.mkdir(parents=True, exist_ok=True)
            fd, filename = tempfile.mkstemp(prefix=".ella-history-backup-",
                                            dir=destination.parent)
            tmp = Path(filename)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                # Link publishes only a complete file and fails if destination
                # exists. No insecure/non-atomic fallback if FS lacks hardlinks.
                os.link(tmp, destination)
            finally:
                tmp.unlink(missing_ok=True)
        return destination

    def backup_revision(self, source):
        """Return a bounded ciphertext token for the exact backup to confirm."""
        with _locked(self.path):
            return _revision_token(_read_ciphertext(Path(source)))

    def restore(self, source, *, expected_revision=None, expected_backup_revision=None):
        """Validate an explicit encrypted backup, then atomically replace store.

        A corrupt backup cannot modify active history. This is a deliberate
        recovery action and can replace a corrupt active file after confirmation
        by the application. Never call this automatically.
        """
        source = Path(source)
        with _locked(self.path):
            # Unlike edit/delete/clear, restore deliberately supports recovering
            # an unreadable active store. The application must confirm replacement
            # and may obtain its bounded raw revision() rather than a snapshot().
            if expected_revision is not None:
                _require_revision(self._read_raw(), expected_revision)
            backup_raw = _read_ciphertext(source)
            _require_revision(backup_raw, expected_backup_revision, backup=True)
            turns = _decode(backup_raw)
            _atomic_write(self.path, _encode(turns))
