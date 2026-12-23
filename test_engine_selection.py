"""No execution of actual engines: synthetic filesystem selection guards."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import engine_selection as selection

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.engine=self.base/"engine"
        self.payload=self.engine/selection.PAYLOAD
        self.payload.mkdir(parents=True)
        self.marker=self.engine/selection.ACTIVE_MARKER
        self.legacy=self.engine/"llama-server.exe"
        self.legacy.write_bytes(b"legacy untouched")
        self.files={selection.RUNNER:b"fake runner"}
        self.files.update({f"lib/ollama/dummy{i}.dll":f"fixture {i}".encode() for i in range(27)})
        for name,content in self.files.items():
            dest=self.payload/name; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(content)
        manifest={"product":"fixture","publisher":"Ollama Inc.","version":"0.40.25",
                  "files":{name:hashlib.sha256(content).hexdigest() for name,content in self.files.items()}}
        (self.base/"signed_engine_manifest.json").write_text(json.dumps(manifest))
        self.patcher=patch.object(selection,"__file__",str(self.base/"engine_selection.py"))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
    def enable(self):
        self.marker.write_bytes(b"enabled\n")
    def select(self):
        return selection.resolve_engine(self.base,self.legacy)
    def test_legacy_before_activation(self):
        self.assertEqual(self.select(),self.legacy)
        self.assertEqual(self.legacy.read_bytes(),b"legacy untouched")
    def test_explicit_valid_and_reversible(self):
        self.enable()
        self.assertEqual(self.select(),self.payload/selection.RUNNER)
        self.marker.unlink()
        self.assertEqual(self.select(),self.legacy)
    def test_invalid_marker_fails_closed(self):
        self.marker.write_text("other path")
        with self.assertRaises(RuntimeError): self.select()
    def test_missing_payload_file_fails_closed(self):
        self.enable(); (self.payload/selection.RUNNER).unlink()
        with self.assertRaises(RuntimeError): self.select()
    def test_modified_file_fails_closed(self):
        self.enable(); (self.payload/selection.RUNNER).write_bytes(b"different")
        with self.assertRaises(RuntimeError): self.select()
    def test_extra_file_fails_closed(self):
        self.enable(); (self.payload/"lib/ollama/unverified.dll").write_bytes(b"other")
        with self.assertRaises(RuntimeError): self.select()
    def test_metadata_file_not_a_trust_source(self):
        self.enable(); (self.payload/"signature-inventory.json").write_text("malformed and ignored")
        self.assertEqual(self.select(),self.payload/selection.RUNNER)
    def test_symlink_payload_fails_closed(self):
        self.enable()
        target=self.payload/"real"; target.write_bytes(b"fixture")
        link=self.payload/"link.dll"
        try: link.symlink_to(target)
        except OSError: self.skipTest("No symlink permission")
        with self.assertRaises(RuntimeError): self.select()

if __name__=="__main__": unittest.main()
