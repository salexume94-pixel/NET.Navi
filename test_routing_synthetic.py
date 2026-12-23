"""Synthetic CLI routing witness, not native Windows/DPAPI/model evidence."""
import builtins
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import patch

class MockHistory:
    data = {}
    corrupt = False
    versions = {}
    backups = {}
    def __init__(self,path):
        self.path=path
    def revision(self):
        return self.versions.get(self.path,0)
    def bump(self):
        self.versions[self.path]=self.revision()+1
    def messages(self):
        if self.corrupt:
            raise ValueError("fixture corrupt")
        return list(self.data.get(self.path,[]))
    def append_turn(self,user,assistant):
        self.data[self.path]=self.messages()+[
            {"role":"user","content":user},{"role":"assistant","content":assistant}]
        self.bump()
    def clear(self):
        self.messages()
        self.data[self.path]=[]
        self.bump()
    def recall_state(self,consent):
        if not consent.is_file():
            return False,[],None
        return True,self.messages(),str((consent.read_bytes(),self.revision()))
    def set_recall(self,consent,enabled):
        if not enabled:
            consent.unlink(missing_ok=True)
            return False,[],None
        current=self.messages()
        self.bump()
        consent.parent.mkdir(parents=True,exist_ok=True)
        consent.write_bytes(str(self.revision()).encode())
        return True,current,str((consent.read_bytes(),self.revision()))
    def append_if_current(self,consent,session_revision,user,assistant):
        active,_,current=self.recall_state(consent)
        if not active or current!=session_revision:
            return False
        self.append_turn(user,assistant)
        return self.recall_state(consent)[2]
    def display_if_current(self,consent,revision,render):
        active,_,current=self.recall_state(consent)
        if not active or current!=revision:return False
        render()
        return True
    def readback(self,consent,render):
        active,_,_=self.recall_state(consent)
        if not active:return False
        turns,_=self.snapshot()
        render(turns)
        return True
    def snapshot(self):
        data=self.messages()
        return [{"user":data[i]["content"],"assistant":data[i+1]["content"]}
                for i in range(0,len(data),2)],self.revision()
    def edit_turn(self,index,user,assistant,*,expected_revision):
        turns=self.messages()
        if expected_revision!=self.revision() or index*2>=len(turns):
            return False
        turns[2*index:2*index+2]=[{"role":"user","content":user},
                                  {"role":"assistant","content":assistant}]
        self.data[self.path]=turns
        self.bump()
        return True
    def delete_turn(self,index,*,expected_revision):
        turns=self.messages()
        if expected_revision!=self.revision() or index*2>=len(turns):
            return False
        del turns[2*index:2*index+2]
        self.data[self.path]=turns
        self.bump()
        return True
    def backup(self,destination):
        self.backups[destination]=self.messages()
        destination.write_bytes(b"synthetic backup fixture; no conversation bytes")
    def backup_revision(self,source):
        return source.read_bytes()
    def restore(self,source,*,expected_revision,expected_backup_revision):
        if (expected_revision!=self.revision()
                or expected_backup_revision!=self.backup_revision(source)):
            return False
        self.data[self.path]=list(self.backups[source])
        type(self).corrupt=False
        self.bump()
        return True

def module(name, **attrs):
    mod=types.ModuleType(name)
    vars(mod).update(attrs)
    sys.modules[name]=mod

module("inference_runtime",launch_server=None)
module("local_memory",Notes=object,normalize_intent=lambda t:t)
module("local_history",History=MockHistory,MAX_USER=1600,MAX_ASSISTANT=2400)
module("local_lookup",run=lambda *args:"fixture lookup only")
module("local_goals",handle=lambda *args:"fixture goal only")
spec=importlib.util.spec_from_file_location("app",str(Path(__file__).with_name("nora_local.py")))
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class Engine:
    def __init__(self,on_ask=None):
        self.requests=[]
        self.on_ask=on_ask
    def ask(self,text,notes,history,*args):
        self.requests.append((text,list(history)))
        if self.on_ask is not None:
            self.on_ask(text)
        return "fixture reply",0,0,text!="unfinished"

class Notes:
    items={}
    def change(self,*args):
        return True

def run(lines,voice=(),on_ask=None,spoken=None):
    engine=Engine(on_ask)
    inp=iter(lines)
    utterances=iter(voice)
    def speech(mode,*args,permit=None):
        if mode=="Listen":
            return next(utterances)
        if spoken is not None and mode=="Speak":
            if permit: permit(lambda:spoken.extend(args))
            else: spoken.extend(args)
        return ""
    out=io.StringIO()
    with patch.object(builtins,"input",side_effect=lambda *a:next(inp)), \
         patch.object(app,"speech",side_effect=speech), \
         contextlib.redirect_stdout(out):
        app.interactive(engine,Notes())
    return engine.requests,out.getvalue()

with tempfile.TemporaryDirectory() as directory:
    app.BASE=Path(directory)
    path=app.BASE/"private"/"history.dat"
    req,out=run(["one unsaved","/history on","first saved","unfinished",
                 "my password is synthetic-only","/web fixture","/remember X = Y",
                 "/listen","/cancel","/listen","","/talk","/quit"],
                ["cancelled fixture","approved audio","/clear","spoken chat","stop listening"])
    retained=MockHistory(path).messages()
    users=[x["content"] for x in retained if x["role"]=="user"]
    assert users==["first saved","approved audio"],users
    assert req[1][1]==[],req
    req,out=run(["restart","/history off","after disable","/quit"])
    assert [x["content"] for x in req[0][1] if x["role"]=="user"]==users
    assert req[1][1]==[]
    req,out=run(["disabled restart","/clear","/quit"])
    assert req[0][1]==[] and MockHistory(path).messages()==[]
    run(["/history on","/quit"])
    MockHistory.corrupt=True
    req,out=run(["blocked prompt","/history off","session only","/quit"])
    assert len(req)==1 and req[0][0]=="session only" and req[0][1]==[] and "left unchanged" in out
    print("PASS: default off, opt-in no retroactive import, completion-only, sensitive/command/tool exclusion, voice confirmation/cancel, restart recall, disable no recall, clear while disabled, corrupt startup fail-closed")

    MockHistory.corrupt=False
    store=MockHistory(path)
    consent=path.with_name("history-enabled")
    # Exercise the actual CLI command router and actual history_controls helper.
    # Edits/deletes/backups/restores are typed controls, never engine requests.
    req,out=run(["session context","/history list","/history backup empty",
                 "still session only","/history on","saved marker",
                 "/history edit 1","corrected marker","corrected response","YES",
                 "/history list","/history backup safe",
                 "/history delete 1","yes","/history restore safe","YES",
                 "/history list extra","/deep /history delete 1",
                 "/listen","/history delete 1","/talk","typed followup","/quit"],
                ["fixture transcript","/history delete 1","stop listening"])
    assert [x[0] for x in req]==["session context","still session only","saved marker","typed followup"],req
    assert req[1][1][0]["content"]=="session context",req
    assert req[2][1]==[] and req[3][1][0]["content"]=="corrected marker",req
    assert "Saved turn 1 edited." in out and "Saved turn 1 deleted." in out
    assert "Encrypted history restored." in out and consent.is_file(),out

    # Corrupt current storage blocks inference but permits explicit recovery
    # with a valid known backup; management itself never enables consent.
    MockHistory.corrupt=True
    req,out=run(["blocked","/history restore safe","YES","after recovery","/quit"])
    assert [x[0] for x in req]==["after recovery"] and req[0][1][0]["content"]=="corrected marker",req
    assert "left unchanged" in out and "Encrypted history restored." in out
    req,out=run(["/history off","/history restore safe","YES","disabled restore chat","/quit"])
    assert not consent.exists() and req==[("disabled restore chat",[])],req
    assert [m["content"] for m in store.messages()]==["corrected marker","corrected response"]

    # Simulate another owner session clearing storage while an answer is in
    # flight, revoking recall, and toggling it off/on. Each invalidates the
    # session revision: no late response can resurrect removed conversation.
    run(["/history on","seed","/quit"])
    def external_clear(text):
        if text=="clear while answering":
            store.clear()
    req,out=run(["clear while answering","next after clear","/quit"],on_ask=external_clear)
    assert req[0][1] and req[1][1]==[],req
    assert "This turn was not saved." in out
    assert [m["content"] for m in store.messages() if m["role"]=="user"]==["next after clear"]
    def external_off(text):
        if text=="off while answering":
            store.set_recall(consent,False)
    req,out=run(["off while answering","next after off","/quit"],on_ask=external_off)
    assert req[0][1] and req[1][1]==[] and not consent.exists(),req
    assert [m["content"] for m in store.messages() if m["role"]=="user"]==["next after clear"]
    run(["/history on","/quit"])
    def external_cycle(text):
        if text=="toggle while answering":
            store.set_recall(consent,False)
            store.set_recall(consent,True)
    spoken=[]
    req,out=run(["/voice on","toggle while answering","/quit"],on_ask=external_cycle,spoken=spoken)
    assert "This turn was not saved." in out and consent.exists(),out
    assert spoken==[],spoken
    assert [m["content"] for m in store.messages() if m["role"]=="user"]==["next after clear"]
    req,out=run(["/talk","/quit"],["off while answering","voice after off","stop listening"],
                on_ask=external_off)
    assert req[0][1] and req[1][1]==[] and not consent.exists(),req
    assert [m["content"] for m in store.messages() if m["role"]=="user"]==["next after clear"]
    run(["/history on","/quit"])
    req,out=run(["/listen","","after confirmed clear","/quit"],
                ["clear while answering"],on_ask=external_clear)
    assert req[0][1] and req[1][1]==[],req
    assert [m["content"] for m in store.messages() if m["role"]=="user"]==["after confirmed clear"]
    req,out=run(["/voice on","ordinary spoken reply","/quit"],spoken=spoken)
    assert spoken==["fixture reply"],spoken
    print("PASS: actual typed history controls; ephemeral context preserved; voice/deep/confirmation safeguards; corrupt restore; consent remains explicit; concurrent clear/off/off-on discard stale in-flight replies (typed, hands-free and confirmed voice)")
