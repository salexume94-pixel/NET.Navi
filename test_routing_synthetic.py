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
    def __init__(self,path):
        self.path=path
    def messages(self):
        if self.corrupt:
            raise ValueError("fixture corrupt")
        return list(self.data.get(self.path,[]))
    def append_turn(self,user,assistant):
        self.data[self.path]=self.messages()+[
            {"role":"user","content":user},{"role":"assistant","content":assistant}]
    def clear(self):
        self.messages()
        self.data[self.path]=[]

def module(name, **attrs):
    mod=types.ModuleType(name)
    vars(mod).update(attrs)
    sys.modules[name]=mod

module("inference_runtime",launch_server=None)
module("local_memory",Notes=object,normalize_intent=lambda t:t)
module("local_history",History=MockHistory)
module("local_lookup",run=lambda *args:"fixture lookup only")
module("local_goals",handle=lambda *args:"fixture goal only")
spec=importlib.util.spec_from_file_location("app",str(Path(__file__).with_name("nora_local.py")))
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class Engine:
    def __init__(self):
        self.requests=[]
    def ask(self,text,notes,history,*args):
        self.requests.append((text,list(history)))
        return "fixture reply",0,0,text!="unfinished"

class Notes:
    items={}
    def change(self,*args):
        return True

def run(lines,voice=()):
    engine=Engine()
    inp=iter(lines)
    utterances=iter(voice)
    def speech(mode,*args):
        return next(utterances) if mode=="Listen" else ""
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
