"""Synthetic privacy witness. Real interactive router and store, fake DPAPI/model/voice."""
from pathlib import Path
import builtins, contextlib, io, sys, tempfile, types, os
from unittest.mock import patch
repo=Path(__file__).resolve().parent
sys.path.insert(0,str(repo))
for name,attrs in {
    "inference_runtime":{"launch_server":None},
    "local_lookup":{"run":lambda *a: (_ for _ in ()).throw(AssertionError("lookup invoked"))},
    "local_goals":{"handle":lambda *a: (_ for _ in ()).throw(AssertionError("goal invoked"))}
}.items():
    mod=types.ModuleType(name)
    vars(mod).update(attrs)
    sys.modules[name]=mod
import local_history as hist, nora_local as app
# Random prefix models DPAPI's distinct ciphertext for different transactions.
# Deliberately reversible; no real data and no encryption claim.
def fixture_dpapi(raw, encrypt):
    return os.urandom(16)+raw[::-1] if encrypt else raw[16:][::-1]
class Engine:
    def ask(self,text,*args):
        # Streaming is imitated explicitly, before persistence/refresh.
        print("Synthetic answer canary",end="",flush=True)
        return "Synthetic answer canary",0,0,True
class Notes: pass
def run(mutation):
    with tempfile.TemporaryDirectory(prefix="ella-postappend-probe-") as tmp, patch.object(hist,"dpapi",fixture_dpapi):
        app.BASE=Path(tmp)
        consent=app.BASE/"private"/"history-enabled"
        store=hist.History(app.BASE/"private"/"history.dat")
        store.set_recall(consent,True)
        original=hist.History.append_if_current
        def raced_append(self,*args,**kwargs):
            outcome=original(self,*args,**kwargs)
            assert outcome
            # Deterministic interleaving after append returns under original
            # implementation lock but before interactive refresh sees it.
            if mutation=="clear":
                store.clear()
            elif mutation=="cycle":
                store.set_recall(consent,False)
                store.set_recall(consent,True)
            elif mutation=="delete":
                store.delete_turn(0)
            return outcome
        spoken=[]
        def speech(mode,*args,permit=None):
            assert mode=="Speak"
            if mutation=="prespeech": store.set_recall(consent,False)
            if permit: permit(lambda:spoken.extend(args))
            else: spoken.extend(args)
        out=io.StringIO()
        lines=iter(("/voice on","Synthetic question canary","/quit"))
        with patch.object(hist.History,"append_if_current",raced_append),patch.object(app,"speech",speech),patch.object(builtins,"input",side_effect=lambda *a:next(lines)),contextlib.redirect_stdout(out):
            app.interactive(Engine(),Notes())
        persisted=len(store.messages())
        streamed="Synthetic answer canary" in out.getvalue()
        print(f"{mutation}: persisted_messages={persisted}; streamed={streamed}; spoken={bool(spoken)}")
        assert streamed == (mutation in ("none","prespeech")), "Protected stale response must not enter console."
        assert persisted==(0 if mutation in ("clear","delete") else 2)
        return bool(spoken)
results={name:run(name) for name in ("none","clear","delete","cycle","prespeech")}
expected={"none":True,"clear":False,"delete":False,"cycle":False,"prespeech":False}
if results!=expected:
    print("FAIL: stale spoken reply after post-append history/consent mutation")
    raise SystemExit(1)
print("PASS: ordinary output/TTS preserved; post-append history/consent changes suppress stale console and speech")
