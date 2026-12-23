"""Native synthetic stdin regression. No model, voice runtime or personal data."""
import os,sys,tempfile,unittest
from pathlib import Path

@unittest.skipUnless(os.name=="nt","requires Windows native job handles")
class NativeOwnedInput(unittest.TestCase):
    def test_legacy_default_stdin_is_devnull(self):
        from windows_owned_process import spawn_owned
        with tempfile.TemporaryDirectory() as d:
            with open(Path(d)/"synthetic.txt","w+b") as out:
                p=spawn_owned([sys.executable,"-c","import sys; print(len(sys.stdin.buffer.read()))"],cwd=d,output=out)
                try:self.assertEqual(p.wait(timeout=10),0)
                finally:p.close()
                out.seek(0);self.assertEqual(out.read().strip(),b"0")
    def test_explicit_anonymous_stdin_echo_and_owned_close(self):
        from windows_owned_process import spawn_owned
        with tempfile.TemporaryDirectory() as d:
            r,w=os.pipe()
            with os.fdopen(r,"rb") as inp,os.fdopen(w,"wb") as send,open(Path(d)/"synthetic.txt","w+b") as out:
                p=spawn_owned([sys.executable,"-c","import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],cwd=d,output=out,input_stream=inp)
                try:
                    send.write(b"dummy owned input");send.close()
                    self.assertEqual(p.wait(timeout=10),0)
                finally:p.close()
                out.seek(0);self.assertEqual(out.read(),b"dummy owned input")
if __name__=="__main__":
    unittest.main(verbosity=2)
