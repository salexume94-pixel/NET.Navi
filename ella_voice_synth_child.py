"""Exact local Piper child: bounded stdin text -> in-memory WAV stdout.
Never starts a microphone, opens a browser, installs, downloads, or saves voice.
"""
from pathlib import Path
import contextlib
import io
import os
import stat
import sys
import wave

MAX_TEXT_BYTES = 4096
MAX_WAV_BYTES = 12 * 1024 * 1024

class BoundedWave(io.BytesIO):
    def write(self, value):
        if self.tell()+len(value)>MAX_WAV_BYTES:
            raise ValueError("Voice waveform exceeds local bound")
        return super().write(value)

def regular_local_file(base, relative):
    root = Path(base)
    root_st=root.lstat()
    if root.is_symlink() or getattr(root_st,"st_file_attributes",0)&0x400 or not stat.S_ISDIR(root_st.st_mode):
        raise ValueError("Unsafe voice directory")
    p = root
    for name in Path(relative).parts:
        if name in ("..", ".", ""):
            raise ValueError("Unexpected voice path")
        p = p/name
        st = p.lstat()
        if p.is_symlink() or getattr(st,"st_file_attributes",0)&0x400:
            raise ValueError("Unsafe voice path")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Expected local voice file")
    return p

def synthesize(text,model,config,voice_factory=None):
    if voice_factory is None:
        from piper import PiperVoice
        voice_factory=PiperVoice.load
    voice=voice_factory(str(model),config_path=str(config),use_cuda=False)
    method=getattr(voice,"synthesize_wav",None)
    if not callable(method):
        raise RuntimeError("Installed Piper does not expose the reviewed WAV synthesis API")
    output=BoundedWave()
    with wave.open(output,"wb") as wav:
        method(text,wav)
    return output.getvalue()

def main():
    base=Path(__file__).resolve().parent
    try:
        model=regular_local_file(base,"models/piper/en_US-amy-medium.onnx")
        config=regular_local_file(base,"models/piper/en_US-amy-medium.onnx.json")
        raw=sys.stdin.buffer.read(MAX_TEXT_BYTES+1)
        if not raw or len(raw)>MAX_TEXT_BYTES:
            return 2
        text=raw.decode("utf-8","strict")
        if not text.strip() or "\x00" in text:
            return 2
        # Keep one private copy of the inherited output pipe. Redirect even
        # native-library stdout/stderr to null before loading Piper.
        with os.fdopen(os.dup(1),"wb") as output, open(os.devnull,"w",encoding="utf-8") as null:
            os.dup2(null.fileno(),1)
            os.dup2(null.fileno(),2)
            with contextlib.redirect_stdout(null),contextlib.redirect_stderr(null):
                wav=synthesize(text,model,config)
            output.write(wav)
            output.flush()
        return 0
    except BaseException:
        return 1

if __name__=="__main__":
    raise SystemExit(main())
