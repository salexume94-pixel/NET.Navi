"""Private, explicit notes and intent helpers for the local NetNavi prototype."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import re
import tempfile
import time
from contextlib import contextmanager

class Blob(C.Structure):
    _fields_ = [("cbData", W.DWORD), ("pbData", C.POINTER(C.c_ubyte))]

def dpapi(data, encrypt):
    lib = C.WinDLL("crypt32", use_last_error=True)
    release = C.WinDLL("kernel32", use_last_error=True).LocalFree
    release.argtypes = (C.c_void_p,)
    release.restype = C.c_void_p
    source = (C.c_ubyte * len(data)).from_buffer_copy(data)
    incoming = Blob(len(data), source)
    result = Blob()
    func = lib.CryptProtectData if encrypt else lib.CryptUnprotectData
    func.argtypes = (C.POINTER(Blob), C.c_void_p, C.c_void_p, C.c_void_p,
                     C.c_void_p, W.DWORD, C.POINTER(Blob))
    func.restype = W.BOOL
    if not func(C.byref(incoming), None, None, None, None, 1, C.byref(result)):
        raise C.WinError(C.get_last_error())
    try:
        return C.string_at(result.pbData, result.cbData)
    finally:
        release(C.cast(result.pbData, C.c_void_p))

def words(x):
    return {t for t in re.findall(r"[a-z0-9]+", str(x).lower())
            if len(t) > 2 and t not in {"the","what","about","with","are","you","can","for","how","remember","did","that","please"}}

def normalize_intent(text):
    # Drop only adjacent, exactly repeated whole statements. Never
    # remove a correction, qualifier, number or a distinct request.
    out = []
    prior = None
    for sentence in re.split(r"(?<=[.!?])\s+|\n+",text.strip()):
        canonical = re.sub(r"\s+"," ",sentence.casefold()).rstrip(".!?")
        if canonical != prior:
            out.append(sentence)
            prior = canonical
    return " ".join(out)

MAX_MEMORY_BYTES = 256 * 1024
LOCK_TIMEOUT_SECONDS = 10


@contextmanager
def notes_lock(path):
    """Serialize read/modify/replace across independent Notes instances."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as handle:
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    # Windows byte-range locks may extend beyond EOF.
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Memory is busy; try again.") from exc
                time.sleep(0.05)
        # Closing the descriptor releases the lock even after an exception.
        # Never delete the lock file: other processes may have it open.
        yield


class Notes:
    def __init__(self, path):
        self.path=Path(path)
        # Preserve eager validation without retaining stale plaintext state.
        with notes_lock(self.path):
            self._read()

    def _read(self):
        try:
            with self.path.open("rb") as stream:
                data = stream.read(MAX_MEMORY_BYTES + 1)
        except FileNotFoundError:
            return {}
        if len(data) > MAX_MEMORY_BYTES:
            raise ValueError("Memory file is unexpectedly large; left untouched")
        items = json.loads(dpapi(data, False).decode("utf-8"))
        if not isinstance(items, dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in items.items()):
            raise ValueError("Memory file format invalid; left untouched")
        return items

    @property
    def items(self):
        with notes_lock(self.path):
            return self._read()

    def change(self,key,value):
        key=key.strip().casefold()
        if not key or len(key)>60:
            raise ValueError("Memory labels must be 1 to 60 characters.")
        if value is not None and not 1<=len(value)<=320:
            raise ValueError("A note must be 1 to 320 characters.")
        with notes_lock(self.path):
            proposed = self._read()
            if value is None:
                if key not in proposed:
                    return False
                del proposed[key]
            else:
                proposed[key] = value
            if len(proposed) > 100:
                raise ValueError("Memory is full. Forget a note first.")
            raw = dpapi(json.dumps(proposed, ensure_ascii=False).encode(), True)
            if len(raw) > MAX_MEMORY_BYTES:
                raise ValueError("Memory file would be unexpectedly large; left untouched")
            fd, name = tempfile.mkstemp(prefix=".nora-memory-", dir=self.path.parent)
            tmp = Path(name)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self.path)
            finally:
                if tmp.exists():
                    tmp.unlink()
            return True

    def retrieve(self,prompt):
        q=words(prompt)
        ranked=[]
        for k,v in self.items.items():
            overlap=q & words(k)
            if overlap:
                ranked.append((len(overlap),k,v[:145]))
        ranked.sort(reverse=True)
        return [{"label":k,"fact":v} for _,k,v in ranked[:2]]
