"""Synthetic dependency seam; never opens a physical microphone."""
import importlib.util
from pathlib import Path
import sys
import unittest
from types import ModuleType,SimpleNamespace
from unittest.mock import Mock,patch

class Tests(unittest.TestCase):
    def load(self,stream,model):
        np=ModuleType("numpy")
        sd=ModuleType("sounddevice");sd.InputStream=stream
        fw=ModuleType("faster_whisper");fw.WhisperModel=model
        spec=importlib.util.spec_from_file_location("whisper_synthetic",Path(__file__).with_name("whisper_voice.py"))
        mod=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"numpy":np,"sounddevice":sd,"faster_whisper":fw}):
            spec.loader.exec_module(mod)
        return mod
    def test_cancel_before_load(self):
        stream=Mock();model=Mock();mod=self.load(stream,model)
        self.assertEqual(mod.listen(cancel=lambda:True),"")
        model.assert_not_called();stream.assert_not_called()
    def test_cancel_during_load_does_not_open_microphone(self):
        stream=Mock();model=Mock();mod=self.load(stream,model)
        cancel=Mock(side_effect=[False,True])
        self.assertEqual(mod.listen(cancel=cancel),"")
        self.assertEqual(model.call_args.kwargs["local_files_only"],True)
        stream.assert_not_called()

if __name__=="__main__":unittest.main()
