"""Explicit, reversible selection of the verified official signed CPU engine.

The install stage must verify Windows Authenticode and exact release provenance.
The runtime pins all selected payload bytes and refuses missing or extra files.
It does not alter Windows policy, certificates or the original runner.
"""
import hashlib
import json
import stat
from pathlib import Path

PAYLOAD = "signed-ollama-0.40.25"
ACTIVE_MARKER = "active-signed-ollama-0.40.25"
RUNNER = "lib/ollama/llama-server.exe"

def _entry_is_safe(path):
    entry = path.lstat()
    if path.is_symlink() or getattr(entry, "st_file_attributes", 0) & 0x400:
        raise RuntimeError("Signed engine contains a reparse point: " + path.name)
    return entry

def _regular(path):
    if not stat.S_ISREG(_entry_is_safe(path).st_mode):
        raise RuntimeError("Expected regular signed engine file: " + path.name)

def resolve_engine(base, legacy):
    engine_dir = Path(base) / "engine"
    marker = engine_dir / ACTIVE_MARKER
    # No activation, no change to previously working path. Once selected,
    # missing or invalid payload is an error, not a silent unsigned fallback.
    try:
        marker.lstat()
    except FileNotFoundError:
        return Path(legacy)
    _entry_is_safe(engine_dir)
    _regular(marker)
    if marker.read_bytes() != b"enabled\n":
        raise RuntimeError("Invalid signed engine activation marker.")
    payload = engine_dir / PAYLOAD
    if not stat.S_ISDIR(_entry_is_safe(payload).st_mode):
        raise RuntimeError("Signed engine payload directory missing.")
    manifest = json.loads(Path(__file__).with_name("signed_engine_manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != "0.40.25" or manifest.get("publisher") != "Ollama Inc.":
        raise RuntimeError("Unrecognized signed engine manifest.")
    expected = manifest["files"]
    if len(expected) != 28 or RUNNER not in expected:
        raise RuntimeError("Incomplete signed engine manifest.")
    present = set()
    def inspect(directory):
        for child in directory.iterdir():
            mode = _entry_is_safe(child).st_mode
            if stat.S_ISDIR(mode):
                inspect(child)
            elif stat.S_ISREG(mode):
                present.add(child.relative_to(payload).as_posix())
            else:
                raise RuntimeError("Unexpected signed engine directory entry.")
    inspect(payload)
    # The inventory JSON is optional metadata and never used as a trust source.
    if present - {"signature-inventory.json"} != set(expected):
        raise RuntimeError("Signed engine payload is missing files or contains unexpected files.")
    for relative, digest in expected.items():
        path = payload / relative
        _regular(path)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise RuntimeError("Signed engine file hash mismatch: " + relative)
    return payload / RUNNER
