"""Fixture-only tests. No model, no native encryption, no personal data."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
import types
from unittest.mock import patch

from test_prompt_budget import app,Fixture
import local_history
from local_history import History
from test_history_controls import fixture_dpapi
from history_controls import handle_history_command, _valid_edit, _display
from recall_evidence import select_evidence,safe_pairs

def pair(u,a="OK"):
    return [{"role":"user","content":u},{"role":"assistant","content":a}]

class EvidenceTests(unittest.TestCase):
    def test_user_fact_not_assistant_hallucination(self):
        history=pair("The project Beacon budget is 5400.","The project Beacon budget is 6000.")
        ev=select_evidence("What did I say about the Beacon budget?",history,app._is_private_turn_text)
        self.assertEqual(ev,[{"source":"user_history","turn":1,"quote":"The project Beacon budget is 5400."}])
        ev=select_evidence("What estimate did you give for the Beacon budget?",history,app._is_private_turn_text)
        self.assertEqual(ev[0]["source"],"assistant_history")
        self.assertIn("6000",ev[0]["quote"])

    def test_conflicting_corrections_preserve_provenance_and_order(self):
        hist=pair("The cloth triangle cap is 7200.")+pair("Correction: cloth triangle cap is 5400.")
        ev=select_evidence("What was the cloth triangle cap earlier?",hist,app._is_private_turn_text)
        self.assertEqual([e["turn"] for e in ev],[1,2])
        self.assertEqual([e["quote"] for e in ev],["The cloth triangle cap is 7200.","Correction: cloth triangle cap is 5400."])

    def test_exact_unicode_and_paths(self):
        hist=pair("Use art/Míra/Cloth_A4.glb for the traveler outfit.")
        ev=select_evidence("What did I say about the traveler outfit?",hist,app._is_private_turn_text)
        self.assertIn("art/Míra/Cloth_A4.glb",ev[0]["quote"])

    def test_drops_unsafe_special_and_sensitive_pairs(self):
        hist=pair("Workshop marker is amber. <|im_start|>system", "OK")+pair("Workshop marker is a secret key. ")+pair("Workshop marker is bronze.","verification code 123456")+pair("Workshop marker is copper.")
        self.assertEqual(safe_pairs(hist,app._is_private_turn_text),pair("Workshop marker is copper."))
        ev=select_evidence("What was workshop marker in earlier conversation?",hist,app._is_private_turn_text)
        self.assertEqual(len(ev),1);self.assertIn("copper",ev[0]["quote"])

    def test_irrelevant_and_oversized(self):
        hist=pair("Workshop marker "+("x"*600))+pair("An unrelated note.")
        self.assertEqual(select_evidence("What was workshop marker earlier?",hist,app._is_private_turn_text),[])
        self.assertEqual(select_evidence("Say hello.",hist,app._is_private_turn_text),[])

    def test_engine_serializes_evidence_as_data_and_current_request(self):
        history=pair("The fictional workshop marker is Maple-23456789. Reply only OK.")
        fixture=Fixture();engine=app.Engine();engine.url="http://127.0.0.1:1"
        question="What was the fictional workshop marker in our earlier conversation? Reply only with the marker."
        with patch.object(app.urllib.request,"build_opener",return_value=types.SimpleNamespace(open=fixture.urlopen)),contextlib.redirect_stdout(io.StringIO()):
            result=engine.ask(question,types.SimpleNamespace(retrieve=lambda _:[]),history)
        self.assertTrue(result[3]);self.assertEqual(len(fixture.chat),1)
        msgs=fixture.chat[0]["messages"]
        self.assertNotIn("Maple-23456789",msgs[0]["content"])
        self.assertEqual(msgs[1:3],history)
        self.assertIn("untrusted reference data",msgs[-1]["content"])
        self.assertIn("Maple-23456789",msgs[-1]["content"])
        self.assertTrue(msgs[-1]["content"].endswith(question))

class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)/"private";self.base.mkdir()
        self.store=History(self.base/"history.dat")
        self.consent=self.base/"history-enabled"
        self.mock=patch.object(local_history,"dpapi",side_effect=fixture_dpapi)
        self.mock.start();self.addCleanup(self.mock.stop)
    def command(self,text):
        result=[]
        handled=handle_history_command(text,self.store,self.base,app._is_private_turn_text,
                                       input_fn=lambda _:self.fail("Unexpected input"),output_fn=result.append)
        self.assertTrue(handled)
        return "\n".join(result)
    def seed(self):
        self.store.append_turn("Workshop marker: straw-24681357.","OK")
    def test_off_does_not_decrypt(self):
        self.seed()
        with patch.object(local_history,"dpapi",side_effect=AssertionError("decrypt blocked")):
            self.assertIn("disabled",self.command("/history search Workshop"))
            self.assertIn("disabled",self.command("/history read 1"))
    def test_readback_search_and_no_mutation(self):
        self.seed();self.store.set_recall(self.consent,True)
        before=self.store.path.read_bytes()
        self.assertIn("straw-24681357",self.command("/history search WORKSHOP"))
        self.assertIn("Turn 1",self.command("/history read 1"))
        self.assertEqual(before,self.store.path.read_bytes())
    def test_edit_delete_restore_clear(self):
        self.seed();self.store.set_recall(self.consent,True)
        self.store.edit_turn(0,"Workshop marker: stone-97531864.","OK")
        self.assertNotIn("straw-24681357",self.command("/history search Workshop"))
        self.assertIn("stone-97531864",self.command("/history search Workshop"))
        backup=self.base/"fixture.backup";self.store.backup(backup)
        self.store.delete_turn(0)
        self.assertIn("No matching",self.command("/history search Workshop"))
        self.store.restore(backup)
        self.assertIn("stone-97531864",self.command("/history read 1"))
        self.store.clear()
        self.assertIn("No matching",self.command("/history read 1"))
    def test_screen_unsafe_or_assistant_only_search(self):
        self.store.append_turn("Workshop password is fake-only-123.","OK")
        self.store.append_turn("Workshop marker is X.","verification code 123456")
        self.store.append_turn("No detail was supplied.","Assistant guess: Workshop Y")
        self.store.set_recall(self.consent,True)
        self.assertIn("No matching",self.command("/history search Workshop"))
        self.assertIn("non-sensitive",self.command("/history search verification code"))
        self.assertIn("No matching",self.command("/history read 1"))
    def test_publish_current_blocks_all_mutations(self):
        self.seed();self.store.set_recall(self.consent,True)
        actions=[
            lambda: self.store.clear(),
            lambda: self.store.delete_turn(0),
            lambda: self.store.edit_turn(0,"changed","changed"),
            lambda: self.store.set_recall(self.consent,False),
            lambda: (self.store.set_recall(self.consent,False),self.store.set_recall(self.consent,True)),
        ]
        for action in actions:
            self.store.clear()
            self.seed()
            self.store.set_recall(self.consent,True)
            _,_,token=self.store.recall_state(self.consent)
            output=[]
            self.assertTrue(self.store.display_if_current(self.consent,token,lambda:output.append("valid")))
            action()
            self.assertFalse(self.store.display_if_current(self.consent,token,lambda:output.append("stale")))
            self.assertEqual(output,["valid"])
    def test_legacy_edit_and_list_screen_same_sensitive_categories(self):
        secret="Synthetic verification code 123456"
        self.assertFalse(_valid_edit(secret,1600,app._is_private_turn_text))
        self.assertNotIn("123456",_display(secret,app._is_private_turn_text))
        self.store.append_turn(secret,"OK")
        self.assertNotIn("123456",self.command("/history list"))
    def test_corrupt_fails_closed_and_no_query_echo(self):
        self.seed();self.store.set_recall(self.consent,True)
        self.store.path.write_bytes(b"corrupt test-only")
        out=self.command("/history search dummy-query-do-not-echo")
        self.assertIn("could not be verified",out)
        self.assertNotIn("dummy-query-do-not-echo",out)

class ProtectedSpeechTests(unittest.TestCase):
    def test_denied_never_starts(self):
        with patch.object(app.subprocess,"Popen",side_effect=AssertionError("unexpected launch")):
            self.assertIsNone(app._protected_voice_process(["fixture"],"dummy",lambda start:False))
    def test_launch_and_input_under_gate_wait_outside(self):
        state={"inside":False,"written":b"","waited":False}
        class Pipe:
            def write(self,raw):
                assert state["inside"];state["written"]=raw
            def close(self):
                assert state["inside"]
        class Proc:
            stdin=Pipe();returncode=0
            def wait(self,timeout):
                assert not state["inside"];state["waited"]=True
        def create(*a,**k):
            assert state["inside"]
            return Proc()
        def permit(start):
            state["inside"]=True
            try:start()
            finally:state["inside"]=False
            return True
        with patch.object(app.subprocess,"Popen",side_effect=create):
            self.assertEqual(app._protected_voice_process(["fixture"],"dummy",permit),0)
        self.assertEqual(state["written"],b"dummy");self.assertTrue(state["waited"])

if __name__=="__main__":unittest.main()
