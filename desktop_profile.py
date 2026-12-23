"""Explicit local display name; separate from assistant identity/auth and chat."""
from pathlib import Path
import unicodedata
from local_memory import dpapi
from local_history import _locked,_atomic_write

DEFAULT_NAME="Owner"
MAX_BYTES=4096

class ProfileError(RuntimeError):pass

def valid_name(name):
    return (isinstance(name,str) and 1<=len(name)<=48 and name==name.strip()
            and any(c.isalnum() for c in name)
            and all(c.isalnum() or c in " .'-_’" for c in name)
            and not any(unicodedata.category(c).startswith("C") for c in name))

class DesktopProfile:
    def __init__(self,base,protect=None,unprotect=None):
        if (protect is None)!=(unprotect is None):raise TypeError("Both privacy callbacks required")
        self.path=Path(base)/"private"/"desktop_profile_v1.dpapi"
        self.protect=protect or (lambda raw:dpapi(raw,True))
        self.unprotect=unprotect or (lambda raw:dpapi(raw,False))
    def _read(self):
        try:
            with self.path.open("rb") as f:raw=f.read(MAX_BYTES+1)
        except FileNotFoundError:return DEFAULT_NAME
        try:
            if not raw or len(raw)>MAX_BYTES:raise ValueError()
            name=self.unprotect(raw).decode("utf-8","strict")
            if not valid_name(name):raise ValueError()
            return name
        except Exception:raise ProfileError("Existing local profile cannot be read; nothing changed.") from None
    def name(self):
        with _locked(self.path):return self._read()
    def set_name(self,name):
        if not valid_name(name):raise ValueError("Use 1–48 letters/numbers and ordinary name punctuation.")
        with _locked(self.path):
            self._read()
            raw=self.protect(name.encode("utf-8"))
            if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:raise ProfileError("Profile write refused.")
            _atomic_write(self.path,raw)
            return name
