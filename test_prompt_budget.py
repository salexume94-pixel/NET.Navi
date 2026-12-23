"""No real model, no Windows, no personal data. Synthetic local API fixture."""
import pathlib, sys, types, tempfile, unittest, json, contextlib, io, random, string
from unittest.mock import patch
from urllib.error import HTTPError
REPO=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(REPO))
for name in ("inference_runtime","local_lookup","local_goals"):
    sys.modules[name]=types.ModuleType(name)
sys.modules["inference_runtime"].launch_server=None
import nora_local as app
class Notes:
    def __init__(self,enabled=False): self.enabled=enabled
    def retrieve(self,text):
        return [{"label":"fixture project","fact":"x"*145}]*2 if self.enabled else []
class Response:
    def __init__(self,value=None): self.value=value
    def read(self,*a): return json.dumps(self.value).encode()
    def __enter__(self): return self
    def __exit__(self,*exc): pass
    def __iter__(self):return iter([b'data: {"choices":[{"delta":{"content":"synthetic"},"finish_reason":"stop"}]}',b'data: [DONE]'])
class Fixture:
    def __init__(self,available=True, malformed=False):
        self.available=available; self.malformed=malformed; self.chat=[]; self.count=0
    def urlopen(self,request,**kw):
        payload=json.loads(request.data)
        if request.full_url.endswith("/v1/chat/completions"):
            self.chat.append(payload);return Response()
        self.count+=1
        if not self.available: raise HTTPError(request.full_url,404,'missing',None,None)
        if request.full_url.endswith("/apply-template"):
            return Response({"prompt":self.render(payload["messages"])})
        if request.full_url.endswith("/tokenize"):
            if self.malformed:return Response({"tokens":[]})
            return Response({"tokens":[1]*self.count_estimate(payload["content"])})
        raise AssertionError("unexpected endpoint")
    @staticmethod
    def render(messages):return "".join("<"+m["role"]+">"+m["content"]+"</turn>" for m in messages)+"<assistant>"
    @staticmethod
    def count_estimate(text):
        # Fixture count, not actual model tokens. Treat non-ASCII as expensive.
        return max(1,sum(3 if ord(c)>127 else 0.3 for c in text).__ceil__())
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name);(self.root/"private").mkdir()
        self.old=app.BASE; app.BASE=self.root;self.addCleanup(setattr,app,'BASE',self.old)
    def ask(self,text,history=(),deep=False,notes=False,endpoint=True,malformed=False):
        fixture=Fixture(endpoint,malformed)
        engine=app.Engine();engine.url="http://127.0.0.1:1"
        stdout=io.StringIO()
        def local_opener(proxy,redirect):
            assert isinstance(proxy,app.urllib.request.ProxyHandler) and proxy.proxies=={}
            assert isinstance(redirect,app._NoInferenceRedirect)
            return types.SimpleNamespace(open=fixture.urlopen)
        with patch.object(app.urllib.request,'build_opener',local_opener),contextlib.redirect_stdout(stdout):
            result=engine.ask(text,Notes(notes),history,deep,False)
        return result,fixture,stdout.getvalue()
    @staticmethod
    def pair(user,assistant):
        return [{"role":"user","content":user},{"role":"assistant","content":assistant}]
    def test_short_recall_fallback(self):
        result,f,notice=self.ask("Recall my project.",self.pair("My project is Beacon.","Noted."),endpoint=False)
        self.assertTrue(result[3]);self.assertEqual([x['role'] for x in f.chat[0]['messages']],['system','user','assistant','user'])
    def test_no_orphan_assistant(self):
        result,f,notice=self.ask("Recall.",self.pair("u"*1600,"a"*2400),notes=True)
        self.assertTrue(result[3]);self.assertEqual([x['role'] for x in f.chat[0]['messages']],['system','user'])
        self.assertIn("older conversation",notice)
    def test_deep_short_pair(self):
        result,f,_=self.ask("Recall.",self.pair("My project is Beacon.","Noted."),deep=True)
        self.assertTrue(result[3]);self.assertEqual(f.chat[0]['max_tokens'],768)
        self.assertEqual(len(f.chat[0]['messages']),4)
    def test_oversize_unicode_rejects_full_live_request(self):
        result,f,notice=self.ask("🧙"*3500)
        self.assertFalse(result[3]);self.assertFalse(f.chat);self.assertIn("not sent",notice)
    def test_long_ascii_normal_endpoint(self):
        text="long test "*349
        result,f,_=self.ask(text,notes=True,deep=True)
        self.assertTrue(result[3]);self.assertEqual(f.chat[0]['messages'][-1]['content'],text.strip())
        self.assertLess(Fixture.count_estimate(Fixture.render(f.chat[0]['messages']))+768+128,4096)
    def test_long_ascii_fallback_reject(self):
        result,f,notice=self.ask("x"*3500,endpoint=False)
        self.assertFalse(result[3]);self.assertFalse(f.chat);self.assertEqual(f.count,1)
    def test_huge_optional_personality_drops_explicitly(self):
        (self.root/'private'/'personality.txt').write_text("🧙"*1800)
        result,f,notice=self.ask("What is my project?",notes=True)
        self.assertTrue(result[3]);self.assertIn("personality preferences",notice)
        self.assertNotIn("🧙",f.chat[0]['messages'][0]['content'])
        self.assertIn("fixture project",f.chat[0]['messages'][0]['content'])
    def test_unavailable_malformed_endpoint(self):
        result,f,notice=self.ask("🧙"*3500,malformed=True)
        self.assertFalse(result[3]);self.assertFalse(f.chat);self.assertIn("not sent",notice)
    def test_complete_latest_pair_priority(self):
        history=self.pair("old "*400,"old "*400)+self.pair("new fact: Beacon","Noted.")
        result,f,notice=self.ask("Recall.",history,notes=True,deep=True)
        self.assertTrue(result[3]);self.assertIn("new fact: Beacon",[m["content"] for m in f.chat[0]['messages']])
        self.assertNotIn("old "*400,[m["content"] for m in f.chat[0]['messages']])
    def test_nonloopback_rejected_without_network(self):
        engine=app.Engine();engine.url="http://example.invalid:8080"
        with patch.object(app.urllib.request,'build_opener',side_effect=AssertionError("HTTP forbidden")):
            with self.assertRaises(ValueError):engine._local_request("/tokenize",b"{}",3)
        engine.url="http://127.0.0.1:65536"
        with self.assertRaises(ValueError):engine._local_request("/tokenize",b"{}",3)
    def test_redirects_never_followed(self):
        handler=app._NoInferenceRedirect()
        for target in ("http://example.invalid/","http://127.0.0.1:4321/"):
            self.assertIsNone(handler.redirect_request(None,None,302,"",{},target))
if __name__=='__main__':unittest.main(verbosity=2)
