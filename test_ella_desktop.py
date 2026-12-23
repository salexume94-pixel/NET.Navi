import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace
from chat_spaces import ChatSpaces,ChatSpaceError
from ella_desktop import Desktop

def encrypt(raw):return b"FAKE"+bytes(x^251 for x in raw)
def decrypt(raw):
    if not raw.startswith(b"FAKE"):raise ValueError()
    return bytes(x^251 for x in raw[4:])
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.s=ChatSpaces(self.temp.name,encrypt,decrypt)
        self.a=self.s.create();self.b=self.s.create()
    def test_default_and_opt_in(self):
        e,r,t=self.s.snapshot(self.a);self.assertFalse(e);self.assertFalse(t)
        self.assertIsNone(self.s.append_if_current(self.a,r,"hello","answer"))
        r=self.s.set_enabled(self.a,True)
        self.assertTrue(self.s.append_if_current(self.a,r,"hello","answer"))
        self.assertEqual(self.s.snapshot(self.b)[2],[])
        self.s=ChatSpaces(self.temp.name,encrypt,decrypt)
        self.assertEqual(self.s.snapshot(self.a)[2][0]["user"],"hello")
        self.assertNotIn(b"hello",self.s.path.read_bytes())
    def test_consent_epochs(self):
        r=self.s.set_enabled(self.a,True)
        self.s.set_enabled(self.a,False);self.s.set_enabled(self.a,True)
        self.assertIsNone(self.s.append_if_current(self.a,r,"hello","answer"))
        cb=Mock();self.assertFalse(self.s.display_if_current(self.a,r,cb,require_enabled=True));cb.assert_not_called()
    def test_private_and_corruption(self):
        r=self.s.set_enabled(self.a,True)
        self.assertIsNone(self.s.append_if_current(self.a,r,"verification code 123456","answer"))
        self.s.path.write_bytes(b"bad")
        with self.assertRaises(ChatSpaceError):self.s.create()
        self.assertEqual(self.s.path.read_bytes(),b"bad")
    def test_clear_preserves_other(self):
        for x in [self.a,self.b]:
            r=self.s.set_enabled(x,True);self.s.append_if_current(x,r,"hello","answer")
        self.s.clear(self.a);self.assertEqual(self.s.snapshot(self.a)[2],[])
        self.assertEqual(len(self.s.snapshot(self.b)[2]),1)
    def test_presenter_completion(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.private_turn=lambda x:False;d._busy=Mock();d.render=Mock();d._status=Mock()
        d.activate=Mock();d.transient={}
        r=self.s.set_enabled(self.a,True)
        d.pending=(1,self.a,True,r,"line one\nline two",[],False)
        d._complete(SimpleNamespace(request_id=1,kind="complete",text="reply"))
        self.assertEqual(self.s.snapshot(self.a)[2][0]["user"],"line one\nline two")
        self.assertEqual(self.s.snapshot(self.b)[2],[])
        d.render.assert_called_once()
    def test_presenter_stale(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.private_turn=lambda x:False;d._busy=Mock();d.render=Mock();d._status=Mock()
        d.activate=Mock();d.transient={}
        r=self.s.set_enabled(self.a,True);d.pending=(1,self.a,True,r,"hello",[],False)
        self.s.set_enabled(self.a,False)
        d._complete(SimpleNamespace(request_id=1,kind="complete",text="reply"))
        d.render.assert_not_called();self.assertEqual(self.s.snapshot(self.a)[2],[])
    def test_attachment_never_persist(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.private_turn=lambda x:False;d._busy=Mock();d.render=Mock();d._status=Mock()
        d.activate=Mock();d.transient={}
        r=self.s.set_enabled(self.a,True)
        d.pending=(1,self.a,True,r,"question",[],True)
        d._complete(SimpleNamespace(request_id=1,kind="complete",text="reply from file"))
        d.render.assert_called_once();self.assertEqual(self.s.snapshot(self.a)[2],[])
    def test_cancel_does_not_restore_deleted_turns(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.private_turn=lambda x:False;d._busy=Mock();d.render=Mock();d._status=Mock()
        d.activate=Mock();d.transient={};d.input=Mock()
        r=self.s.set_enabled(self.a,True);r=self.s.append_if_current(self.a,r,"prior","private")
        d.pending=(1,self.a,True,r,"hello",[{"user":"prior","assistant":"private"}],False)
        self.s.clear(self.a)
        d._complete(SimpleNamespace(request_id=1,kind="cancelled",text=""))
        d.render.assert_not_called();d.activate.assert_called_once_with(self.a)
    def test_post_submit_gate_error_cancels_and_restores_attachment(self):
        d=Desktop.__new__(Desktop)
        d.active=self.a;d.pending=None;d.pending_failed=False;d.pending_attachment=None
        d.enabled=False;d.saved_revision=self.s.snapshot(self.a)[1];d.transient={};d.serial=0
        d.action_running=False;d.closing=False;d.input=Mock();d.input.get.return_value="Owner draft"
        d.attachment=("study.txt","Reference material");d.attach_label=Mock();d.remove_btn=Mock()
        d.deep=Mock();d.notes=Mock();d.deep.get.return_value=False;d.notes.get.return_value=False
        d.private_turn=lambda _:False
        d.spaces=Mock(wraps=self.s);d.spaces.display_if_current.side_effect=OSError("read failed after submission")
        d.worker=Mock();d.worker.busy=True;d._busy=Mock();d._status=Mock();d.render=Mock();d.activate=Mock()
        d.send()
        self.assertIsNotNone(d.pending);self.assertTrue(d.pending_failed)
        d.worker.submit.assert_called_once();d.worker.cancel.assert_called_once()
        self.assertIsNone(d.attachment)
        d.input.get.return_value=""
        d.spaces.display_if_current.side_effect=None
        d._complete(SimpleNamespace(request_id=1,kind="complete",text="should not be shown"))
        self.assertIsNone(d.pending);self.assertFalse(d.pending_failed)
        d.input.insert.assert_called_once_with("1.0","Owner draft")
        self.assertEqual(d.attachment,("study.txt","Reference material"))
        self.assertEqual(self.s.snapshot(self.a)[2],[])
        self.assertFalse(any(call.kwargs.get("answer") is not None for call in d.render.call_args_list))
    def test_lookup_blocks_mutations_and_withholds_after_external_clear(self):
        import queue
        from unittest.mock import patch
        d=Desktop.__new__(Desktop)
        d.active=self.a;d.pending=None;d.action_running=True;d.enabled=False;d.closing=False
        d.spaces=Mock(wraps=self.s);d.save_var=Mock();d._status=Mock();d.root=Mock()
        d.worker=Mock();d.worker.poll.return_value=[];d._busy=Mock();d._show_local_result=Mock()
        with patch("ella_desktop.messagebox.askyesno") as confirm,patch("ella_desktop.simpledialog.askstring") as title,patch("ella_desktop.filedialog.askopenfilename") as picker:
            d.clear_chat();d.rename_chat();d.toggle_save();d.attach_file();d.choose_avatar();d.clear_avatar()
            confirm.assert_not_called();title.assert_not_called();picker.assert_not_called()
        self.assertFalse(d.spaces.clear.called)
        revision=self.s.snapshot(self.a)[1];self.s.clear(self.a)
        d.action_events=queue.Queue();d.action_events.put(("lookup",(self.a,False,revision,"result",True)))
        d.poll()
        d._show_local_result.assert_not_called();d._status.assert_any_call("Chat changed; public lookup result withheld.")
        self.assertFalse(d.action_running)
    def test_sidebar_pinned_group_order_and_unpin(self):
        d=Desktop.__new__(Desktop)
        d.spaces=self.s;d.list=Mock();d.pin_btn=Mock();d.active=self.a
        d.pending=None;d.action_running=False;d._status=Mock()
        d._reload_list()
        self.assertEqual(d.list_ids,[None,self.b,self.a])
        d.toggle_pin()
        self.assertEqual(d.list_ids,[None,self.a,None,self.b])
        self.assertEqual(d.ids,[self.a,self.b])
        self.assertTrue(self.s.list_spaces()[0]["pinned"])
        d.toggle_pin()
        self.assertEqual(d.list_ids,[None,self.b,self.a])
        self.assertFalse(ChatSpaces(self.temp.name,encrypt,decrypt).list_spaces()[0]["pinned"])
    def test_sidebar_auto_title_after_safe_save_only(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.list=Mock();d.pin_btn=Mock();d.title=Mock();d.active=self.a
        e,r,_=self.s.snapshot(self.a);self.assertFalse(e)
        d._maybe_title(self.a,r);d.title.set.assert_not_called()
        r=self.s.set_enabled(self.a,True)
        r=self.s.append_if_current(self.a,r,"Plan my Blender mesh work","Here is a plan.")
        d._maybe_title(self.a,r)
        d.title.set.assert_called_once_with("Blender and 3D modeling")
        self.assertEqual(self.s.snapshot(self.b)[2],[])
        restored=ChatSpaces(self.temp.name,encrypt,decrypt)
        self.assertEqual(restored.list_spaces()[0]["title"],"Blender and 3D modeling")
        self.s.set_enabled(self.a,False);d._reload_list()
        self.assertEqual(d.rows[self.a]["title"],"New Chat")
    def test_voice_dispatch_requires_current_consent(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.voice_replies=True;d.private_turn=lambda _:False
        d.voice=Mock();d.stop_btn=Mock();d._status=Mock()
        r=self.s.set_enabled(self.a,True)
        d._start_voice(self.a,r,True,"safe answer",7)
        permit=d.voice.submit.call_args.kwargs["permit"]
        playback=Mock();self.assertTrue(permit(playback));playback.assert_called_once()
        self.s.set_enabled(self.a,False)
        stale=Mock();self.assertFalse(permit(stale));stale.assert_not_called()
    def test_no_voice_if_disabled_or_sensitive(self):
        d=Desktop.__new__(Desktop);d.spaces=self.s;d.active=self.a;d.closing=False
        d.voice_replies=False;d.private_turn=lambda _:False;d.voice=Mock()
        d._start_voice(self.a,"rev",False,"reply",1);d.voice.submit.assert_not_called()
        d.voice_replies=True;d.private_turn=lambda _:True
        d._start_voice(self.a,"rev",False,"sensitive",2);d.voice.submit.assert_not_called()
if __name__=="__main__":unittest.main()
