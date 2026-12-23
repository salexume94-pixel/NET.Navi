"""Actual Engine.ask prompt assembly via deterministic loopback fixture; no model."""
import contextlib,io,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from test_prompt_budget import app,Fixture,Notes
from ella_identity import IdentityStore,context_for

def enc(raw):return b"TEST"+raw
def dec(raw):return raw[4:]

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.old=app.BASE;app.BASE=self.base;self.addCleanup(setattr,app,"BASE",self.old)
        self.store=IdentityStore(self.base,protect=enc,unprotect=dec)
    def ask(self,text,snapshot,*,deep=False):
        fixture=Fixture();engine=app.Engine();engine.url="http://127.0.0.1:1"
        with patch.object(app.urllib.request,"build_opener",return_value=types.SimpleNamespace(open=fixture.urlopen)),contextlib.redirect_stdout(io.StringIO()):
            result=engine.ask(text,Notes(False),(),deep,False,identity_context=context_for(snapshot,text))
        return result,fixture
    def test_explicit_identity_context_bounded_and_not_system_authority(self):
        a=self.store.snapshot()
        a=self.store.edit_soul(a.revision,"Artist","Use gentle color descriptions.",name="Nova")
        a=self.store.set_fact(a.revision,"project color","Synthetic turquoise.")
        a=self.store.set_consent(a.revision,True)
        result,f=self.ask("What is the project color?",a,deep=True)
        self.assertTrue(result[3])
        payload=f.chat[-1];system=payload["messages"][0]["content"];user=payload["messages"][-1]["content"]
        self.assertIn("Nova",system);self.assertIn("silhouette",system)
        self.assertNotIn("Synthetic turquoise",system);self.assertNotIn("gentle color",system)
        self.assertIn("Synthetic turquoise",user);self.assertIn("gentle color",user)
        self.assertTrue(user.endswith("What is the project color?"))
        self.assertLess(Fixture.count_estimate(Fixture.render(payload["messages"]))+payload["max_tokens"]+128,4096)
    def test_disabled_context_name_only_and_no_facts(self):
        a=self.store.snapshot()
        a=self.store.edit_soul(a.revision,"Poet","Synthetic owner style.",name="Nova")
        a=self.store.set_fact(a.revision,"project color","Synthetic turquoise.")
        result,f=self.ask("What is the project color?",a)
        self.assertTrue(result[3]);joined=" ".join(x["content"] for x in f.chat[-1]["messages"])
        self.assertIn("Nova",joined)
        self.assertNotIn("Synthetic turquoise",joined);self.assertNotIn("Synthetic owner style",joined)
    def test_large_current_request_does_not_truncate(self):
        a=self.store.snapshot()
        a=self.store.set_consent(a.revision,True)
        text="🧙"*3500
        result,f=self.ask(text,a)
        self.assertFalse(result[3]);self.assertFalse(f.chat)
if __name__=="__main__":unittest.main()
