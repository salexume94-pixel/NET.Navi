"""One cancellable, non-UI model session. No device tools or persistence."""
from __future__ import annotations
import contextlib
from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from typing import Callable

MAX_RECORD=96*1024
MAX_TEXT=3500
MAX_REPLY=8192
MAX_TURNS=12

class BusyError(RuntimeError): pass
class Cancelled(RuntimeError): pass
class SessionError(RuntimeError): pass
class CleanupError(RuntimeError): pass

@dataclass(frozen=True)
class WorkerEvent:
    kind: str
    request_id: int | None = None
    text: str = ""
    detail: str = ""
    first_seconds: float | None = None
    elapsed_seconds: float | None = None

@dataclass(frozen=True)
class Request:
    request_id: int
    text: str
    turns: tuple[tuple[str,str], ...]
    deep: bool=False
    use_notes: bool=False

def freeze_turns(turns=()):
    pair_list=[]
    for turn in turns:
        if isinstance(turn,dict) and set(turn)=={"user","assistant"}:
            pair=(turn["user"],turn["assistant"])
        elif isinstance(turn,(list,tuple)) and len(turn)==2:
            pair=tuple(turn)
        else: raise ValueError("Expected complete chat-local user/assistant pairs")
        if (not all(isinstance(x,str) and x.strip() and "\x00" not in x for x in pair)
                or len(pair[0])>1600 or len(pair[1])>2400):
            raise ValueError("Invalid chat-local turn")
        pair_list.append(pair)
        if len(pair_list)>MAX_TURNS:pair_list.pop(0)
    return tuple(pair_list)

def validate_text(text):
    if (not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT
            or "\x00" in text or text.lstrip().startswith("/")):
        raise ValueError("Enter an ordinary chat message, not an app command")
    text.encode("utf-8","strict")
    return text

def encode_frame(value):
    raw=json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf-8")+b"\n"
    if len(raw)>MAX_RECORD: raise ValueError("Session frame exceeds size limit")
    return raw

def read_frame(stream):
    raw=stream.readline(MAX_RECORD+1)
    if not raw:return None
    if len(raw)>MAX_RECORD or not raw.endswith(b"\n"):raise SessionError("Invalid session frame")
    value=json.loads(raw)
    if not isinstance(value,dict):raise SessionError("Invalid session record")
    return value

def request_frame(req):
    return {"kind":"ask","id":req.request_id,"text":req.text,"turns":req.turns,
            "deep":req.deep,"use_notes":req.use_notes}

def _python_executable():
    path=Path(sys.executable)
    if os.name=="nt" and path.name.lower()=="pythonw.exe":
        path=path.with_name("python.exe")
    if not path.is_file():raise SessionError("Python runtime unavailable")
    return str(path)

class ChildSession:
    """One exact Python child; only controller thread touches Popen.
    Child owns existing Windows model Job. Pipe EOF kills child on GUI loss.
    """
    def __init__(self,cancel, *, helper=None, startup_timeout=140, reply_timeout=150,
                 cleanup_timeout=12, command=None):
        self.cancel=cancel
        self.helper=Path(helper or Path(__file__).with_name("ella_session_child.py"))
        self.startup_timeout=startup_timeout
        self.reply_timeout=reply_timeout
        self.cleanup_timeout=cleanup_timeout
        self.command=command
        self.proc=None
        self.records=queue.Queue(maxsize=8)
        self.reader=None
        self.writer=None
        self.read_failed=threading.Event()
        self.poisoned=False

    def _read_records(self):
        try:
            while True:
                rec=read_frame(self.proc.stdout)
                if rec is None:break
                try:self.records.put_nowait(rec)
                except queue.Full:
                    self.read_failed.set();break
        except Exception:self.read_failed.set()
        finally:self.read_failed.set()

    def _wait_record(self,cancel,timeout):
        deadline=time.monotonic()+timeout
        while True:
            if cancel.is_set():raise Cancelled()
            try:return self.records.get(timeout=min(.05,max(.001,deadline-time.monotonic())))
            except queue.Empty:pass
            if self.read_failed.is_set() or self.proc.poll() is not None:
                raise SessionError("Model session ended before response")
            if time.monotonic()>=deadline:raise SessionError("Model session timed out")

    def __enter__(self):
        if self.cancel.is_set():raise Cancelled()
        command=self.command or [_python_executable(),"-I","-B",str(self.helper)]
        if self.command is None and not self.helper.is_file():
            raise SessionError("Model session helper unavailable")
        kwargs=dict(stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    cwd=self.helper.parent,bufsize=0)
        if os.name=="nt":kwargs["creationflags"]=getattr(subprocess,"CREATE_NO_WINDOW",0)
        self.proc=subprocess.Popen(command,**kwargs)
        self.reader=threading.Thread(target=self._read_records,name="ella-pipe-read",daemon=True)
        self.reader.start()
        try:
            ready=self._wait_record(self.cancel,self.startup_timeout)
            if ready!={"kind":"ready"}: raise SessionError("Model session did not become ready")
            return self
        except BaseException:
            self._stop(abrupt=True)
            raise

    def _write(self,value,cancel,timeout=3):
        raw=encode_frame(value)
        done=threading.Event()
        failure=[]
        proc=self.proc
        def write():
            try:
                view=memoryview(raw)
                while view:
                    size=proc.stdin.write(view)
                    if not size:raise OSError("Session input closed")
                    view=view[size:]
                proc.stdin.flush()
            except Exception:failure.append(True)
            finally:done.set()
        self.writer=threading.Thread(target=write,name="ella-pipe-write",daemon=True)
        self.writer.start()
        deadline=time.monotonic()+timeout
        while not done.wait(.05):
            if cancel.is_set():raise Cancelled()
            if self.proc.poll() is not None or time.monotonic()>=deadline:
                raise SessionError("Model session input unavailable")
        if cancel.is_set():raise Cancelled()
        if failure:raise SessionError("Model session input failed")

    def ask(self,request,cancel):
        self.cancel=cancel
        try:
            self._write(request_frame(request),cancel)
            reply=self._wait_record(cancel,450 if request.deep else self.reply_timeout)
            if reply.get("id")!=request.request_id:raise SessionError("Unexpected response ID")
            if reply.get("kind")=="error":raise SessionError("Model request failed")
            if reply.get("kind")!="complete" or not isinstance(reply.get("text"),str):
                raise SessionError("Unexpected session response")
            text=reply["text"]
            if not text.strip() or len(text)>MAX_REPLY or "\x00" in text:
                raise SessionError("Invalid or incomplete response")
            def duration(name):
                v=reply.get(name)
                return float(v) if type(v) in (float,int) and 0<=v<=600 else None
            return WorkerEvent("complete",request.request_id,text,
                               first_seconds=duration("first_seconds"),
                               elapsed_seconds=duration("elapsed_seconds"))
        except BaseException:
            self.poisoned=True
            raise

    def _stop(self,abrupt=False):
        proc=self.proc
        if proc is None:return
        try:
            if proc.poll() is None and not abrupt:
                try:
                    self._write({"kind":"shutdown"},threading.Event(),timeout=2)
                    proc.wait(timeout=3)
                except Exception:abrupt=True
            if proc.poll() is None:
                # Exact process handle, never PID/name enumeration.
                proc.terminate()
                proc.wait(timeout=self.cleanup_timeout)
            if proc.poll() is None:raise CleanupError("Could not confirm session child exit")
        except Exception as exc:
            raise CleanupError("Could not confirm owned session cleanup") from exc
        finally:
            if proc.poll() is not None:
                for obj in (proc.stdin,proc.stdout):
                    try:obj.close()
                    except OSError:pass
                for t in (self.writer,self.reader):
                    if t is not None:t.join(timeout=.2)
                self.proc=None

    def __exit__(self,exc_type,exc,tb):
        self._stop(abrupt=self.poisoned or self.cancel.is_set() or exc_type is not None)

class ModelWorker:
    """UI submits immutable data, cancels, polls events. One serial request.

    session_factory(cancel_event) returns context manager yielding session
    with ask(Request,cancel_event) returning WorkerEvent or text.
    """
    def __init__(self,session_factory:Callable|None=None):
        self._factory=session_factory or ChildSession
        self._lock=threading.Lock()
        self._wake=threading.Event()
        self._stopping=threading.Event()
        self._done=threading.Event()
        self._events=deque()
        self._active=None
        self._pending=None
        self._cancel_event=None
        self._next_id=1
        self._thread=None

    @property
    def busy(self):
        with self._lock:return self._active is not None or self._pending is not None

    @property
    def is_closed(self):return self._done.is_set()

    def start(self):
        with self._lock:
            if self._stopping.is_set() or self._done.is_set():raise SessionError("Worker is closing")
            if self._thread is None:
                self._thread=threading.Thread(target=self._run,name="ella-model-worker",daemon=False)
                self._thread.start()
        return self

    def submit(self,text,*,request_id=None,turns=(),deep=False,use_notes=False):
        value=validate_text(text)
        frozen=freeze_turns(turns)
        if type(deep) is not bool or type(use_notes) is not bool:raise ValueError("Boolean request options required")
        with self._lock:
            if self._stopping.is_set() or self._done.is_set():raise SessionError("Worker is closing")
            if self._active is not None or self._pending is not None:raise BusyError("Model is busy")
            if request_id is None:request_id=self._next_id
            if type(request_id) is not int or request_id<self._next_id:raise ValueError("Request IDs must increase")
            request=Request(request_id,value,frozen,deep,use_notes)
            encode_frame(request_frame(request))
            self._next_id=request_id+1
            self._pending=request
            self._cancel_event=threading.Event()
            self._wake.set()
        self.start()
        return request_id

    def cancel(self):
        with self._lock:
            request=self._active or self._pending
            if request is not None:
                self._cancel_event.set()
                self._wake.set()
                return True
            for event in reversed(self._events):
                if event.kind=="complete":
                    self._events.remove(event)
                    self._events.append(WorkerEvent("cancelled",event.request_id))
                    return True
            return False

    def close(self):
        with self._lock:
            if self._stopping.is_set():return
            self._stopping.set()
            if self._cancel_event:self._cancel_event.set()
            self._events=deque(e for e in self._events if e.kind not in ("complete","ready","starting"))
            self._wake.set()
            if self._thread is None:
                self._done.set()
                self._events.append(WorkerEvent("closed",detail="session_closed"))

    def poll(self):
        with self._lock:
            events=list(self._events)
            self._events.clear()
            return events

    def _emit(self,event):
        with self._lock:
            if not self._stopping.is_set() or event.kind in ("error","closed"):
                self._events.append(event)

    def _run(self):
        stack=None
        session=None
        failure=False
        try:
            while not self._stopping.is_set():
                self._wake.wait(.1);self._wake.clear()
                with self._lock:
                    if self._stopping.is_set():break
                    request=self._pending
                    self._pending=None
                    if request is None:continue
                    self._active=request
                    cancel=self._cancel_event
                event=None
                try:
                    if cancel.is_set():raise Cancelled()
                    if session is None:
                        self._emit(WorkerEvent("starting",request.request_id))
                        stack=contextlib.ExitStack()
                        session=stack.enter_context(self._factory(cancel))
                        if cancel.is_set():raise Cancelled()
                        self._emit(WorkerEvent("ready",request.request_id))
                    result=session.ask(request,cancel)
                    if cancel.is_set():raise Cancelled()
                    event=(result if isinstance(result,WorkerEvent) else
                           WorkerEvent("complete",request.request_id,result))
                    if event.kind!="complete" or event.request_id!=request.request_id or not isinstance(event.text,str) or not event.text.strip():
                        raise SessionError("Invalid completed result")
                except Cancelled:
                    event=WorkerEvent("cancelled",request.request_id)
                except CleanupError:
                    failure=True
                    event=WorkerEvent("error",request.request_id,detail="Owned session cleanup unverified; check process state before retrying.")
                except Exception:
                    event=WorkerEvent("error",request.request_id,detail="The local model could not finish. Nothing was saved.")
                if event is not None and event.kind!="complete":
                    if stack is not None:
                        try:stack.close()
                        except Exception:
                            failure=True
                            event=WorkerEvent("error",request.request_id,detail="Owned session cleanup unverified; check process state before retrying.")
                    stack=None;session=None
                with self._lock:
                    if not self._stopping.is_set():
                        if cancel.is_set() and event.kind=="complete":
                            self._events.append(WorkerEvent("cancelled",request.request_id))
                        else:self._events.append(event)
                    self._active=None
                    self._cancel_event=None
                if failure:break
        finally:
            if stack is not None:
                try:stack.close()
                except Exception:
                    failure=True
                    self._emit(WorkerEvent("error",detail="Owned session cleanup unverified; do not start another model."))
            with self._lock:
                self._pending=None
                self._active=None
                self._cancel_event=None
                self._stopping.set()
                self._done.set()
                self._events.append(WorkerEvent("closed",detail="cleanup_unverified" if failure else "session_closed"))
