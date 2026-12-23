"""Bounded, encrypted Windows conversation history.

Only the application may append completed, non-sensitive user/assistant chat
turns. The model receives reference context, never a write/delete/restore tool.
This store is separate from explicit notes and does not import old histories.
"""
from contextlib import contextmanager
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
    """Only write encrypted bytes. Replace after flushing; old file on failure."""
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


def _read_ciphertext(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_CIPHERTEXT + 1)
    if not raw or len(raw) > MAX_CIPHERTEXT:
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


class History:
    """A private per-account store. Read fresh under lock before modifying.

    Keeps the most recent 12 completed turns. Clear/delete remove from active
    history, not pre-existing external backups or filesystem recovery media.
    Backup/restore must be distinct explicit application actions; DPAPI backup
    remains bound to the Windows account and machine's available DPAPI keys.
    """

    def __init__(self, path):
        self.path = Path(path)

    def _read(self):
        try:
            raw = _read_ciphertext(self.path)
        except FileNotFoundError:
            return []
        return _decode(raw)

    def messages(self):
        with _locked(self.path):
            turns = self._read()
        return [{"role": role, "content": turn[role]}
                for turn in turns for role in ("user", "assistant")]

    def append_turn(self, user, assistant):
        turn = {"user": _text(user, MAX_USER),
                "assistant": _text(assistant, MAX_ASSISTANT)}
        with _locked(self.path):
            turns = self._read()
            turns = (turns + [turn])[-MAX_TURNS:]
            _atomic_write(self.path, _encode(turns))

    def clear(self):
        with _locked(self.path):
            self._read()  # Never silently clear an unreadable/unknown-version store.
            _atomic_write(self.path, _encode([]))

    def delete_turn(self, index):
        if type(index) is not int or index < 0:
            raise ValueError("Conversation turn index must be a nonnegative integer")
        with _locked(self.path):
            turns = self._read()
            if index >= len(turns):
                return False
            del turns[index]
            _atomic_write(self.path, _encode(turns))
            return True

    def edit_turn(self, index, user, assistant):
        """Replace a pair through an explicit owner action, not model output."""
        if type(index) is not int or index < 0:
            raise ValueError("Conversation turn index must be a nonnegative integer")
        replacement = {"user": _text(user, MAX_USER),
                       "assistant": _text(assistant, MAX_ASSISTANT)}
        with _locked(self.path):
            turns = self._read()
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

    def restore(self, source):
        """Validate an explicit encrypted backup, then atomically replace store.

        A corrupt backup cannot modify active history. This is a deliberate
        recovery action and can replace a corrupt active file after confirmation
        by the application. Never call this automatically.
        """
        source = Path(source)
        with _locked(self.path):
            turns = _decode(_read_ciphertext(source))
            _atomic_write(self.path, _encode(turns))
