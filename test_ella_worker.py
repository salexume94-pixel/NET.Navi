import contextlib,subprocess,sys,threading,time,unittest
from pathlib import Path
from ella_worker import (ModelWorker,ChildSession,WorkerEvent,BusyError,Cancelled,
                         CleanupError,SessionError,freeze_turns,validate_text,request_frame,Request)

CHILD=r'''
import json,sys,time
mode=sys.argv[1]
if mode=="startup":time.sleep(60)
print(json.dumps({"kind":"ready"}),flush=True)
for line in sys.stdin:
 d=json.loads(line)
 if d["kind"]=="shutdown":break
 if d["text"]=="BLOCK":time.sleep(60)
 if d["text"]=="BAD":print("not-json",flush=True);continue
 if d["text"]=="WRONG":d["id"]+=1
 answer="reply "+d["text"]+" "+str(len(d["turns"]))
 print(json.dumps({"kind":"complete","id":d["id"],"text":answer,
                   "first_seconds":1.0,"elapsed_seconds":2.0}),flush=True)
'''

def eventually(pred,timeout=4):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if pred():return
        time.sleep(.01)
    raise AssertionError("condition timed out")

class Workers(unittest.TestCase):
    def setUp(self):
        self.instances=[]
        self.sessions=[]
        self.spectator=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"])
        self.addCleanup(self.clean)
    def clean(self):
        for w in self.instances:w.close()
        for w in self.instances:eventually(lambda:w.is_closed)
        if self.spectator.poll() is None:self.spectator.terminate()
        self.spectator.wait(timeout=2)
    def make(self,mode="normal"):
        def factory(cancel):
            s=ChildSession(cancel,helper=Path(__file__),command=[sys.executable,"-u","-c",CHILD,mode],
                           startup_timeout=2,reply_timeout=3,cleanup_timeout=2)
            self.sessions.append(s)
            return s
        w=ModelWorker(factory);self.instances.append(w);return w
    def await_events(self,w,kind):
        result=[]
        def done():
            result.extend(w.poll())
            return any(e.kind==kind for e in result)
        eventually(done)
        return result
    def test_lazy_single_reused_session(self):
        w=self.make();w.start();self.assertEqual(len(self.sessions),0)
        a=w.submit("one",turns=[{"user":"u","assistant":"a"}])
        events=self.await_events(w,"complete")
        self.assertEqual([(e.request_id,e.text) for e in events if e.kind=="complete"],[(a,"reply one 1")])
        b=w.submit("two",turns=())
        self.assertEqual([e.text for e in self.await_events(w,"complete") if e.kind=="complete"],["reply two 0"])
        self.assertGreater(b,a);self.assertEqual(len(self.sessions),1)
        w.close();eventually(lambda:w.is_closed)
        self.assertIsNone(self.sessions[0].proc);self.assertIsNone(self.spectator.poll())

    def test_ui_nonblocking_serial_cancel_generation(self):
        w=self.make();t=time.monotonic()
        w.submit("BLOCK")
        self.assertLess(time.monotonic()-t,.3)
        self.await_events(w,"ready")
        with self.assertRaises(BusyError):w.submit("second")
        t=time.monotonic();self.assertTrue(w.cancel());self.assertLess(time.monotonic()-t,.3)
        events=self.await_events(w,"cancelled")
        self.assertFalse(any(e.kind=="complete" for e in events))
        self.assertIsNone(self.sessions[0].proc);self.assertIsNone(self.spectator.poll())
        w.submit("new")
        self.assertEqual([e.text for e in self.await_events(w,"complete") if e.kind=="complete"],["reply new 0"])
        self.assertEqual(len(self.sessions),2)
    def test_close_during_startup(self):
        w=self.make("startup");w.submit("hello")
        self.await_events(w,"starting")
        t=time.monotonic();w.close();self.assertLess(time.monotonic()-t,.3)
        eventually(lambda:w.is_closed)
        self.assertIsNone(self.sessions[0].proc)
        self.assertFalse(any(e.kind=="complete" for e in w.poll()))
        self.assertIsNone(self.spectator.poll())
    def test_close_during_generation(self):
        w=self.make();w.submit("BLOCK")
        self.await_events(w,"ready")
        w.close();eventually(lambda:w.is_closed)
        self.assertIsNone(self.sessions[0].proc)
        self.assertFalse(any(e.kind=="complete" for e in w.poll()))
        self.assertIsNone(self.spectator.poll())
    def test_cancel_unpolled_result(self):
        w=self.make();w.submit("quick")
        eventually(lambda:not w.busy)
        self.assertTrue(w.cancel())
        events=w.poll()
        self.assertFalse(any(e.kind=="complete" for e in events))
        self.assertTrue(any(e.kind=="cancelled" for e in events))
    def test_close_unpolled_result(self):
        w=self.make();w.submit("quick")
        eventually(lambda:not w.busy)
        w.close();eventually(lambda:w.is_closed)
        self.assertFalse(any(e.kind=="complete" for e in w.poll()))
    def test_malformed_protocol_retires_child(self):
        w=self.make();w.submit("BAD")
        self.assertTrue(any(e.kind=="error" for e in self.await_events(w,"error")))
        self.assertIsNone(self.sessions[0].proc)
        self.assertIsNone(self.spectator.poll())
    def test_wrong_id_no_result(self):
        w=self.make();w.submit("WRONG")
        self.assertFalse(any(e.kind=="complete" for e in self.await_events(w,"error")))
        self.assertIsNone(self.sessions[0].proc)
    def test_closed_rejects_submission(self):
        w=self.make();w.close();self.assertTrue(w.is_closed)
        with self.assertRaises(SessionError):w.submit("anything")
    def test_freeze_turns(self):
        data=[{"user":"u","assistant":"a"}]
        frozen=freeze_turns(data);data[0]["user"]="changed"
        self.assertEqual(frozen,(("u","a"),))
    def test_explicit_options_protocol(self):
        rec=request_frame(Request(9,"dummy",(("u","a"),),True,True))
        self.assertEqual(rec["deep"],True)
        self.assertEqual(rec["use_notes"],True)
        default=request_frame(Request(10,"dummy",()))
        self.assertFalse(default["use_notes"])
        self.assertFalse(default["deep"])
    @unittest.skipUnless(sys.platform!="win32","Cloud-only native gate probe")
    def test_production_native_refuses_nonwindows(self):
        p=subprocess.run([sys.executable,"-I","-B",str(Path(__file__).with_name("ella_session_child.py"))],capture_output=True,timeout=2)
        self.assertNotEqual(p.returncode,0)
        self.assertIn(b'"kind":"error"',p.stdout)
    def test_slash_tool_rejected(self):
        w=self.make()
        with self.assertRaises(ValueError):w.submit("/web confidential")
        self.assertEqual(len(self.sessions),0)
    def test_cleanup_error_never_restarts(self):
        class Broken:
            def __enter__(self):return self
            def ask(self,r,c):raise SessionError()
            def __exit__(self,*a):raise CleanupError()
        w=ModelWorker(lambda c:Broken());self.instances.append(w);w.submit("hello")
        eventually(lambda:w.is_closed)
        self.assertTrue(any(e.kind=="closed" and e.detail=="cleanup_unverified" for e in w.poll()))
        with self.assertRaises(SessionError):w.submit("retry")

if __name__=="__main__":unittest.main(verbosity=2)
