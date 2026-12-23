"""Private local model subprocess; explicit chat only, no persistence/tools."""
import contextlib
import io
import os
from pathlib import Path
import queue
import sys
import threading

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from ella_worker import encode_frame,read_frame,validate_text,freeze_turns,MAX_REPLY

class NoGlobalNotes:
    def retrieve(self,text):return []

def main():
    source=sys.stdin.buffer
    sink=sys.stdout.buffer
    inbox=queue.Queue(maxsize=1)
    ended=threading.Event()
    def read_input():
        try:
            while not ended.is_set():
                message=read_frame(source)
                if message is None:break
                try:inbox.put_nowait(message)
                except queue.Full:break
                if message.get("kind")=="shutdown":return
        except Exception:pass
        # Parent EOF while HTTP blocked: close this child's owned Windows Job.
        if not ended.is_set():os._exit(2)
    def send(value):
        sink.write(encode_frame(value));sink.flush()
    try:
        if os.name!="nt":raise RuntimeError("Native model helper requires Windows")
        marker=ROOT/"engine"/"active-signed-ollama-0.40.25"
        from engine_selection import resolve_engine
        legacy=ROOT/"engine"/"llama-server.exe"
        selected=resolve_engine(ROOT,legacy)
        if selected==legacy or not marker.is_file():raise RuntimeError("Signed engine not activated")
        import inference_runtime as runtime
        def signed_only(base,old):
            selected=resolve_engine(base,old)
            if selected==Path(old) or selected!=ROOT/"engine"/"signed-ollama-0.40.25"/"lib"/"ollama"/"llama-server.exe":
                raise RuntimeError("Signed activation required for desktop")
            return selected
        # Check selection again inside actual runtime launch. Removing the
        # marker between preflight and launch must not fall back to legacy.
        runtime.resolve_engine=signed_only
        import nora_local as app
        # Exact existing compact trust facts, correct only the interface
        # descriptor for this GUI transport. Lookup remains disabled.
        original_prompt=app.chat_system_prompt
        def desktop_prompt(online=False,deep=False):
            return original_prompt(False,deep).replace(
                "Windows Python CLI","Windows Ella desktop app").replace(
                "Separate browser; lookup off; /online required. Encrypted notes, manual goals, turn voice, requested lookups.",
                "This chat is offline; only explicit UI controls manage local data. Model replies cannot run tools.").replace(
                "No autonomous workers/swarm/GUI chat/live avatar.",
                "No autonomous workers/swarm/live avatar.")
        app.chat_system_prompt=desktop_prompt
        thread=threading.Thread(target=read_input,name="ella-session-input",daemon=True)
        thread.start()
        with contextlib.redirect_stdout(io.StringIO()),app.Engine() as engine:
            send({"kind":"ready"})
            previous=0
            while True:
                data=inbox.get()
                if data=={"kind":"shutdown"}:break
                ident=data.get("id")
                try:
                    if set(data)!={"kind","id","text","turns","deep","use_notes"} or data["kind"]!="ask":
                        raise ValueError("Invalid request")
                    if type(ident) is not int or ident<=previous:raise ValueError("Invalid identifier")
                    if type(data["deep"]) is not bool or type(data["use_notes"]) is not bool:
                        raise ValueError("Invalid options")
                    previous=ident
                    text=validate_text(data["text"])
                    turns=freeze_turns(data["turns"])
                    history=[{"role":role,"content":content} for pair in turns
                             for role,content in zip(("user","assistant"),pair)]
                    # Explicit notes are opt-in per request, read-only. Never
                    # instantiate legacy History or import old conversations.
                    notes=(app.Notes(ROOT/"private"/"memory.dat") if data["use_notes"] else NoGlobalNotes())
                    # Load only the explicit local identity store for this request;
                    # never import legacy conversation history or other agents.
                    from ella_identity import IdentityStore, context_for
                    identity=context_for(IdentityStore(ROOT).snapshot(),text)
                    with contextlib.redirect_stdout(io.StringIO()):
                        answer,first,elapsed,complete=engine.ask(text,notes,history,data["deep"],False,identity_context=identity)
                    if not complete or not answer.strip() or len(answer)>MAX_REPLY:
                        raise ValueError("Incomplete response")
                    send({"kind":"complete","id":ident,"text":answer,
                          "first_seconds":first,"elapsed_seconds":elapsed})
                except Exception:
                    send({"kind":"error","id":ident})
                    break
        return 0
    except Exception:
        try:send({"kind":"error"})
        except Exception:pass
        return 1
    finally:ended.set()

if __name__=="__main__":
    raise SystemExit(main())
