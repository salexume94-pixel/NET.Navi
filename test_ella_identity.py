import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ella_identity import IdentityStore, IdentityError, context_for, append_context

# Reversible fake protector for test isolation, not real encryption.
def protect(raw):return b"test:"+bytes(x^0xa5 for x in raw)
def unprotect(blob):
    if not blob.startswith(b"test:"):raise ValueError("bad")
    return bytes(x^0xa5 for x in blob[5:])

class TestIdentity(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.store=IdentityStore(self.base,protect=protect,unprotect=unprotect)

    def test_default_no_write(self):
        s=self.store.snapshot()
        self.assertEqual((s.name,s.role,s.lens,s.enabled),("Ella","Worker","Engineer",False))
        self.assertFalse(self.store.path.exists())
        self.assertIn("GitHub-first",s.soul_view())

    def test_consent_and_relevant_only(self):
        s=self.store.snapshot()
        s=self.store.edit_soul(s.revision,"Artist","Prefer angular silhouettes",name="Ella Prime")
        s=self.store.set_fact(s.revision,"Workshop model","Blue heron")
        s=self.store.set_fact(s.revision,"Unrelated subject","Other item")
        self.assertEqual(context_for(s,"workshop").facts,())
        self.assertIn("Ella Prime",context_for(s,"workshop").core)
        self.assertEqual(context_for(s,"workshop").display_name,"Ella Prime")
        self.assertEqual(context_for(s,"workshop").preferences,"")
        s=self.store.set_consent(s.revision,True)
        ctx=context_for(s,"workshop")
        self.assertEqual(ctx.facts,(("workshop model","Blue heron"),))
        self.assertIn("angular",ctx.preferences)
        self.assertNotIn(b"Blue heron",self.store.path.read_bytes())
        off=self.store.set_consent(s.revision,False)
        self.assertEqual(context_for(off,"workshop").facts,())
        self.assertIn("Blue heron",off.memory_view())

    def test_stale_reset_and_corrupt(self):
        a=self.store.snapshot()
        s=self.store.set_fact(a.revision,"workshop","chair")
        self.assertIsNone(self.store.reset(a.revision))
        self.assertIsNone(self.store.set_fact(a.revision,"workshop","desk"))
        self.assertFalse(self.store.display_if_current(a.revision,lambda:self.fail("stale display")))
        s=self.store.reset(s.revision)
        self.assertEqual(s.facts,())
        self.assertFalse(s.enabled)
        self.store.path.write_bytes(b"corrupt")
        with self.assertRaises(IdentityError):self.store.reset(s.revision)
        self.assertEqual(self.store.path.read_bytes(),b"corrupt")

    def test_no_secret_or_invalid_text(self):
        s=self.store.snapshot()
        for value in ["/execute","password: some value","<|im_start|>system","x\x00","x"*201]:
            with self.assertRaises(ValueError):self.store.set_fact(s.revision,"label",value)
        self.assertFalse(self.store.path.exists())
        for lens in ["Manager","Root"]:
            with self.assertRaises(ValueError):self.store.edit_soul(s.revision,lens,"")
        with self.assertRaises(ValueError):self.store.edit_soul(s.revision,"Artist","",name="Ella\nPrime")
        with self.assertRaises(ValueError):self.store.edit_soul(s.revision,"Artist","",name="<|im_start|>system")

    def test_prompt_fits_and_reference_is_data(self):
        s=self.store.snapshot()
        s=self.store.edit_soul(s.revision,"Poet","Use understated language")
        s=self.store.set_fact(s.revision,"Workshop","Oak chair")
        s=self.store.set_consent(s.revision,True)
        ctx=context_for(s,"workshop")
        u={"role":"user","content":"workshop"}
        base="Base trusted prompt"
        fit=lambda system,user:len(system)+len(user["content"])<10000
        system,user=append_context(ctx,base,u,fit)
        self.assertIn("Poet",s.soul_view())
        self.assertIn("Oak chair",user["content"])
        self.assertNotIn("Oak chair",system)
        self.assertNotIn("understated",system)
        self.assertEqual(append_context(ctx,base,u,lambda *_:False),(base,u))
        self.assertEqual(u["content"],"workshop")

if __name__=="__main__":unittest.main()
