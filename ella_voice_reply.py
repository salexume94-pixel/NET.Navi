"""Opt-in, serial local voice replies; no Tk, model inference or plaintext WAV.
Synthesis uses one atomically job-owned Python Piper helper over anonymous pipes;
playback uses the existing optional local sounddevice output dependency.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
import io
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import threading
import time
import wave

from recall_evidence import safe_text
from ella_voice_synth_child import MAX_TEXT_BYTES,MAX_WAV_BYTES,regular_local_file

BASE=Path(__file__).resolve().parent
_SENSITIVE=re.compile(
    r"(?i)\b(?:password|passphrase|api[ _-]?key|access[ _-]?token|refresh[ _-]?token|"
    r"secret[ _-]?key|private[ _-]?key|recovery[ _-]?phrase|login|credentials?|"
    r"verification[ _-]?code|otp|cvv|cvc|seed phrase)\b|"
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]+|"
    r"github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,})\b"
)
class VoiceReplyError(RuntimeError): pass
class VoiceUnavailable(VoiceReplyError): pass
class VoiceCancelled(VoiceReplyError): pass
class VoiceCleanupError(VoiceReplyError): pass

@dataclass(frozen=True)
class VoiceEvent:
    kind: str
    request_id: int|None = None
    detail: str = ""

@dataclass
class _Task:
    request_id: int
    text: str
    permit: object
    cancelled: threading.Event

def _python_executable():
    p=Path(sys.executable)
    if os.name=="nt" and p.name.lower()=="pythonw.exe":
        p=p.with_name("python.exe")
    st=p.lstat()
    if not p.is_absolute() or not stat.S_ISREG(st.st_mode) or p.is_symlink() or getattr(st,"st_file_attributes",0)&0x400:
        raise VoiceUnavailable("Local Python voice runtime unavailable.")
    return str(p)

def validate_wave(data):
    if not isinstance(data,bytes) or not 44<=len(data)<=MAX_WAV_BYTES or data[:4]!=b"RIFF" or data[8:12]!=b"WAVE":
        raise VoiceUnavailable("Local voice returned invalid audio.")
    if struct.unpack("<I",data[4:8])[0]+8!=len(data):
        raise VoiceUnavailable("Local voice returned incomplete audio.")
    try:
        with wave.open(io.BytesIO(data),"rb") as wav:
            channels,width,rate,frames=(wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getnframes())
            if channels!=1 or width!=2 or not 8000<=rate<=48000 or not 0<frames<=rate*120:
                raise ValueError("Audio format outside the local voice bound")
            pcm=wav.readframes(frames)
            if len(pcm)!=frames*2:
                raise ValueError("Incomplete PCM audio")
    except (wave.Error,EOFError,ValueError) as exc:
        raise VoiceUnavailable("Local voice returned unsupported audio.") from None
    return pcm,rate

class PiperPipeSynth:
    """Actual installed Piper API in a fixed, job-owned Python child."""
    def __init__(self,base=BASE,*,spawn=None,timeout=90):
        self.base=Path(base)
        self._spawn=spawn
        self.timeout=timeout
    def __call__(self,text,cancel,gate):
        if self._spawn is None and os.name!="nt":
            raise VoiceUnavailable("Local Windows voice runtime unavailable.")
        try:
            helper=regular_local_file(self.base,"ella_voice_synth_child.py")
            regular_local_file(self.base,"models/piper/en_US-amy-medium.onnx")
            regular_local_file(self.base,"models/piper/en_US-amy-medium.onnx.json")
            exe=_python_executable()
        except (OSError,ValueError,VoiceReplyError):
            raise VoiceUnavailable("Local Piper voice and configuration are required.") from None
        spawn=self._spawn
        if spawn is None:
            from windows_owned_process import spawn_owned
            spawn=spawn_owned
        raw=text.encode("utf-8")
        if not raw or len(raw)>MAX_TEXT_BYTES:
            raise VoiceUnavailable("Reply exceeds voice length limit; text remains available.")
        proc=None; reader=None; writer=None
        pipe_objects=[]
        read_done=threading.Event();write_done=threading.Event()
        errors=threading.Event();chunks=[]
        def pair():
            r,w=os.pipe()
            a=os.fdopen(r,"rb",buffering=0);b=os.fdopen(w,"wb",buffering=0)
            pipe_objects.extend((a,b));return a,b
        try:
            child_in,parent_in=pair()
            parent_out,child_out=pair()
            def start():
                nonlocal proc
                proc=spawn([exe,"-I","-B",str(helper)],cwd=self.base,output=child_out,input_stream=child_in)
            if not gate(start):raise VoiceCancelled()
            child_in.close();child_out.close()

            def receive():
                total=0
                try:
                    while True:
                        part=parent_out.read(65536)
                        if not part:break
                        total+=len(part)
                        if total>MAX_WAV_BYTES:raise ValueError("Voice output exceeded bound")
                        chunks.append(part)
                except BaseException:errors.set()
                finally:read_done.set()
            def send():
                try:
                    if not cancel.is_set():
                        view=memoryview(raw)
                        while view and not cancel.is_set():
                            n=parent_in.write(view)
                            if not n:raise OSError("Voice input closed")
                            view=view[n:]
                except BaseException:errors.set()
                finally:
                    parent_in.close()
                    write_done.set()
            reader=threading.Thread(target=receive,name="ella-voice-pipe-reader",daemon=False)
            reader.start()
            writer=threading.Thread(target=send,name="ella-voice-pipe-writer",daemon=False)
            if not gate(writer.start):raise VoiceCancelled()
            deadline=time.monotonic()+self.timeout;next_guard=time.monotonic()
            while True:
                if cancel.is_set():raise VoiceCancelled()
                now=time.monotonic()
                if now>=next_guard:
                    if not gate(lambda:None):raise VoiceCancelled()
                    next_guard=now+.25
                if errors.is_set():raise VoiceUnavailable("Local voice pipe failed.")
                rc=proc.poll()
                if rc is not None and read_done.is_set() and write_done.is_set():
                    if rc!=0:raise VoiceUnavailable("Local Piper synthesis failed or is unavailable.")
                    data=b"".join(chunks)
                    validate_wave(data)
                    return data
                if now>=deadline:raise VoiceUnavailable("Local voice synthesis timed out.")
                cancel.wait(.025)
        finally:
            # Close the exact job first. This unblocks both pipe workers even
            # when the child is stuck; no process-name termination.
            cleanup_error=False
            if proc is not None:
                try:proc.close()
                except Exception:cleanup_error=True
            # Before joining, close parent-held child endpoints even if start failed.
            for name in ("child_in","child_out"):
                obj=locals().get(name)
                if obj is not None and not obj.closed:
                    try:obj.close()
                    except OSError:cleanup_error=True
            for thread in (writer,reader):
                if thread is not None and thread.ident is not None:
                    thread.join(timeout=2)
                    if thread.is_alive():cleanup_error=True
            for obj in pipe_objects:
                try:obj.close()
                except OSError:cleanup_error=True
            if cleanup_error:raise VoiceCleanupError("Could not confirm exact local voice cleanup.")

class MemoryPlayback:
    """Short PCM blocks to sounddevice; nothing is written to disk."""
    def __init__(self,stream_factory=None):
        self._factory=stream_factory
    def __call__(self,data,cancel,gate):
        pcm,rate=validate_wave(data)
        factory=self._factory
        if factory is None:
            try:from sounddevice import RawOutputStream as factory
            except ImportError:raise VoiceUnavailable("Local audio output dependency is unavailable.") from None
        stream=None;finished=False
        try:
            if not gate(lambda:None):raise VoiceCancelled()
            # Opening the output handle emits no audio. Start only after the
            # exact revision check, without constructing a device under lock.
            stream=factory(samplerate=rate,channels=1,dtype="int16",latency="low")
            if not gate(stream.start):raise VoiceCancelled()
            # Gate initiation and each bounded ~20ms block. Never hold the
            # encrypted-history lock during the possibly blocking device write.
            # Already emitted audio cannot be withdrawn.
            block=max(2,(rate//50)*2)
            for offset in range(0,len(pcm),block):
                if cancel.is_set() or not gate(lambda:None):raise VoiceCancelled()
                if cancel.is_set():raise VoiceCancelled()
                stream.write(pcm[offset:offset+block])
            if cancel.is_set() or not gate(lambda:None):raise VoiceCancelled()
            finished=True
        finally:
            if stream is not None:
                try:
                    if finished:stream.stop()
                    else:stream.abort()
                finally:stream.close()

class VoiceReplyController:
    """Single nonblocking worker. Events contain status only, never speech text."""
    def __init__(self,*,base=BASE,synth=None,playback=None,private_turn=None):
        self.synth=synth or PiperPipeSynth(base)
        self.playback=playback or MemoryPlayback()
        self._private=private_turn or (lambda t:bool(_SENSITIVE.search(t)))
        self._lock=threading.RLock();self._wake=threading.Event()
        self._done=threading.Event();self._events=deque(maxlen=24)
        self._pending=None;self._active=None;self._closing=False
        self._thread=None;self._next=1

    @property
    def busy(self):
        with self._lock:return self._pending is not None or self._active is not None
    @property
    def is_closed(self):return self._done.is_set()

    def submit(self,text,*,permit,request_id=None):
        if not callable(permit):raise VoiceReplyError("Exact reply permission gate required.")
        if not safe_text(text,self._private) or _SENSITIVE.search(text) or len(text.encode("utf-8"))>MAX_TEXT_BYTES:
            raise VoiceReplyError("Private or overlength reply is not sent to voice output.")
        with self._lock:
            if self._closing or self._done.is_set():raise VoiceReplyError("Voice worker is closing.")
            if self._active is not None or self._pending is not None:raise VoiceReplyError("Voice reply is already active.")
            rid=self._next if request_id is None else request_id
            if type(rid) is not int:raise VoiceReplyError("Invalid reply identity.")
            self._next+=1
            self._pending=_Task(rid,text,permit,threading.Event())
            if self._thread is None:
                self._thread=threading.Thread(target=self._run,name="ella-voice-reply",daemon=False)
                self._thread.start()
            self._wake.set()
            return rid

    def poll(self):
        with self._lock:
            result=list(self._events);self._events.clear();return result
    def _emit(self,kind,task,detail=""):
        with self._lock:self._events.append(VoiceEvent(kind,task.request_id,detail))

    def cancel(self):
        with self._lock:
            if self._pending:self._pending.cancelled.set()
            if self._active:self._active.cancelled.set()
            self._wake.set()
    def close(self):
        with self._lock:
            self._closing=True
            self.cancel()
            if self._thread is None:self._done.set()

    def _gate(self,task,action):
        if task.cancelled.is_set():return False
        ran=False
        def guarded():
            nonlocal ran
            with self._lock:
                if self._closing or self._active is not task or task.cancelled.is_set():return
                action()
                ran=True
        # Permit is the existing exact ChatSpaces revision callback. It must
        # execute guarded synchronously under its store lock when still valid.
        valid=task.permit(guarded)
        return bool(valid and ran)

    def _run(self):
        try:
            while True:
                self._wake.wait()
                with self._lock:
                    self._wake.clear()
                    task=self._pending
                    self._pending=None
                    if task is None:
                        if self._closing:return
                        continue
                    self._active=task
                gate=lambda cb:self._gate(task,cb)
                try:
                    if not gate(lambda:None):raise VoiceCancelled()
                    self._emit("started",task,"Preparing local voice reply.")
                    data=self.synth(task.text,task.cancelled,gate)
                    if not gate(lambda:None):raise VoiceCancelled()
                    self.playback(data,task.cancelled,gate)
                    if task.cancelled.is_set():raise VoiceCancelled()
                    self._emit("complete",task,"Local voice reply complete.")
                except VoiceCancelled:
                    self._emit("cancelled",task,"Voice reply stopped.")
                except VoiceUnavailable:
                    self._emit("unavailable",task,"Local Piper voice or audio output is unavailable.")
                except VoiceCleanupError:
                    self._emit("error",task,"Could not confirm local voice cleanup; worker stopped.")
                    with self._lock:self._closing=True
                except BaseException:
                    self._emit("error",task,"Local voice reply failed.")
                finally:
                    with self._lock:
                        self._active=None
                        if self._closing:return
                        if self._pending is not None:self._wake.set()
        finally:self._done.set()
