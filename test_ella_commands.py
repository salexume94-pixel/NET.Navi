import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from ella_commands import DesktopCommands

class FakeNotes:
    def __init__(self,path): self.items = {}
    def change(self,k,v):
        k=k.casefold()
        if v is None:return self.items.pop(k,None) is not None
        self.items[k]=v;return True

class FakeSpaces:
    def __init__(self):
        self.enabled=True;self.rev="old"
        self.turns=[{"user":"my workshop is Blue Heron","assistant":"Noted."}]
    def snapshot(self,i):return self.enabled,self.rev,list(self.turns) if self.enabled else []
    def is_current(self,i,r):return r==self.rev
    def set_enabled(self,i,want): self.enabled=want;self.rev="consent"
    def edit_turn(self,i,r,n,u,a):
        if r!=self.rev:return None
        self.turns[n]={"user":u,"assistant":a};self.rev="edited";return self.rev
    def delete_turn(self,i,r,n):
        if r!=self.rev:return None
        self.turns.pop(n);self.rev="deleted";return self.rev

class TestCommands(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.notes={}
        self.spaces=FakeSpaces()
        self.bridge=DesktopCommands(base=Path(self.tmp.name), spaces=self.spaces,
            is_private=lambda s:"password" in s.casefold(),
            notes_factory=lambda p:self.notes.setdefault(p,FakeNotes(p)))
    def call(self,text,**kw):
        return self.bridge.execute(text,active="chat",**kw)
    def test_routes_only_direct_owner(self):
        self.assertFalse(self.call("hi").handled)
        for opts in [dict(source="voice"),dict(attached=True),dict(is_busy=lambda:True)]:
            self.assertIn("direct typed input" if not "is_busy" in opts else "finish",self.call("/history delete 1",**opts).text)
        self.assertEqual(len(self.spaces.turns),1)
    def test_read_and_revision(self):
        r=self.call("/history search workshop")
        self.assertIn("Blue Heron",r.text);self.assertTrue(r.sensitive)
        self.assertEqual(r.chat_revision,("chat","old"))
        self.assertNotIn("Blue Heron",self.call("/history search password").text)
        self.call("/history off");self.assertIn("disabled",self.call("/history read 1").text)
        self.assertNotIn("Blue Heron",self.call("/history read 1").text)
    def test_edit_delete(self):
        self.assertFalse(self.call("/history edit 1",ask=lambda _: "updated").refresh)
        self.assertEqual(self.spaces.rev,"old")
        answers=iter(["Green workshop","Noted."])
        r=self.call("/history edit 1",ask=lambda _:next(answers),confirm=lambda _:True)
        self.assertTrue(r.refresh);self.assertIn("Green workshop",self.call("/history read 1").text)
        def stale(_):
            self.spaces.rev="changed";return True
        self.assertIn("changed",self.call("/history delete 1",confirm=stale).text)
        self.assertEqual(len(self.spaces.turns),1)
        self.assertTrue(self.call("/history delete 1",confirm=lambda _:True).refresh)
        self.assertEqual(len(self.spaces.turns),0)
    def test_notes_and_goal(self):
        yes=lambda _:True
        self.call("/remember favorite = blue",confirm=yes)
        self.assertIn("favorite",self.call("/memory").text)
        self.assertIn("Cancelled",self.call("/forget favorite").text)
        self.call("/forget favorite",confirm=yes)
        self.assertNotIn("favorite",self.call("/memory").text)
        self.call("/goal workshop = finish chair | checked joints",confirm=yes)
        self.assertIn("open",self.call("/goals").text)
        self.call("/goal-checkpoint workshop = sand seat",confirm=yes)
        self.assertIn("sand seat",self.call("/goals").text)
        self.call("/goal-done workshop = all joints passed",confirm=yes)
        self.assertIn("1 point",self.call("/points").text)
    def test_web_never_runs(self):
        yes=lambda _:True
        self.assertIsNone(self.call("/web wood",confirm=yes).lookup)
        self.call("/online")
        self.assertIsNone(self.call("/web wood").lookup)
        self.assertIsNone(self.call("/web password",confirm=yes).lookup)
        self.assertEqual(self.call("/web wood",confirm=yes).lookup,("web","wood"))
        self.call("/offline")
        self.assertIsNone(self.call("/weather Raleigh, NC",confirm=yes).lookup)
        self.assertIn("Unsupported",self.call("/run powershell.exe").text)
    @patch("ella_commands.handle_history_command")
    def test_legacy_uses_real_handler_contract(self,handle):
        class FakeHistory:
            def recall_state(self,consent): return True,[],"legacy-revision"
            def display_if_current(self,consent,revision,callback):
                if revision!="legacy-revision":return False
                callback();return True
        self.bridge.history_factory=lambda _:FakeHistory()
        handle.side_effect=lambda *args,**kw: kw["output_fn"]("synthetic result")
        r=self.call("/legacy-history list")
        self.assertTrue(r.sensitive);self.assertEqual(r.text,"synthetic result")
        self.assertEqual(r.legacy_revision,"legacy-revision")
        self.assertTrue(self.bridge.display_legacy_if_current(r.legacy_revision,lambda:None))
        self.assertFalse(self.bridge.display_legacy_if_current("stale",lambda:None))
        self.assertEqual(handle.call_args.args[0],"/history list")

if __name__=="__main__":unittest.main()
