"""Integration seams: synthetic encrypted fixtures only, no browser/files outside temp."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
from types import SimpleNamespace
from ella_desktop import Desktop
from ella_permissions import PermissionSupervisor
from ella_identity import IdentityStore
from ella_activity import ActivityStore
from chat_spaces import ChatSpaces

def enc(raw):return b"FAKE"+bytes(x^211 for x in raw)
def dec(raw):
    if not raw.startswith(b"FAKE"):raise ValueError()
    return bytes(x^211 for x in raw[4:])

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.store=ChatSpaces(self.base/"private",enc,dec)
        self.ident=self.store.create()
        self.d=Desktop.__new__(Desktop)
        self.d.active=self.ident;self.d.pending=None;self.d.action_running=False;self.d.closing=False
        self.d.root=Mock();self.d._status=Mock();self.d.private_turn=lambda _:False
        self.d.attach_label=Mock();self.d.remove_btn=Mock();self.d.attachment=None
        self.d.permission_supervisor=PermissionSupervisor(self.base/"private",enc,dec)
        self.d.activity_store=ActivityStore(self.base/"private",enc,dec)
        self.path=self.base/"study.txt";self.path.write_text("Local study fixture.")
    def test_attachment_denied_never_executes_read(self):
        d=self.d
        d._attachment_decision=Mock(return_value=("deny",None))
        with patch("ella_desktop.filedialog.askopenfilename",return_value=str(self.path)),patch.object(d.permission_supervisor,"execute_read",wraps=d.permission_supervisor.execute_read) as read,patch("ella_desktop.messagebox.askyesno") as include:
            d.attach_file()
            read.assert_not_called();include.assert_not_called()
        self.assertIsNone(d.attachment)
        self.assertEqual(d.permission_supervisor.list_grants()[0]["state"],"denied")
        events=d.activity_store.snapshot()[1]
        self.assertIn(("approval","denied"),[(e["kind"],e["status"]) for e in events])
    def test_read_after_grant_and_separate_inclusion(self):
        d=self.d;d._attachment_decision=Mock(return_value=("once",None))
        with patch("ella_desktop.filedialog.askopenfilename",return_value=str(self.path)),patch("ella_desktop.messagebox.askyesno",return_value=False) as review:
            d.attach_file();review.assert_called_once()
        self.assertIsNone(d.attachment)
        self.assertEqual(d.permission_supervisor.list_grants()[0]["state"],"consumed")
        d._attachment_decision=Mock(return_value=("conversation",None))
        with patch("ella_desktop.filedialog.askopenfilename",return_value=str(self.path)),patch("ella_desktop.messagebox.askyesno",return_value=True):
            d.attach_file()
        self.assertEqual(d.attachment,("study.txt","Local study fixture."))
        self.assertEqual(self.store.snapshot(self.ident)[2],[])
        events=d.activity_store.snapshot()[1]
        self.assertIn(("attachment","completed"),[(e["kind"],e["status"]) for e in events])
        self.assertNotIn("fixture",repr(events))
    def test_identity_revision_invalidates_completed_result(self):
        d=self.d;d.spaces=self.store;d.identity=IdentityStore(self.base,protect=enc,unprotect=dec)
        r=self.store.set_enabled(self.ident,True)
        old=d.identity.snapshot();d.pending_identity_revision=old.revision
        d.pending=(1,self.ident,True,r,"draft",[],False);d.pending_failed=False;d.pending_attachment=None
        d._busy=Mock();d.render=Mock();d.activate=Mock();d.transient={};d.input=Mock();d.input.get.return_value=""
        d.identity.set_consent(old.revision,True)
        d._complete(SimpleNamespace(request_id=1,kind="complete",text="stale answer"))
        self.assertEqual(self.store.snapshot(self.ident)[2],[])
        self.assertIsNone(d.pending);d.input.insert.assert_called_once_with("1.0","draft")
        d._status.assert_any_call("Identity changed; stale response withheld. Draft restored.")
    def test_voice_permit_requires_current_identity_and_chat(self):
        d=self.d;d.spaces=self.store;d.identity=IdentityStore(self.base,protect=enc,unprotect=dec)
        d._voice_identity_revision=d.identity.snapshot().revision
        d.voice_replies=True;d.voice=Mock();d.stop_btn=Mock()
        rev=self.store.set_enabled(self.ident,True)
        d._start_voice(self.ident,rev,True,"safe reply",4)
        permit=d.voice.submit.call_args.kwargs["permit"]
        playback=Mock();self.assertTrue(permit(playback));playback.assert_called_once()
        d.identity.set_consent(d._voice_identity_revision,True)
        late=Mock();self.assertFalse(permit(late));late.assert_not_called()

    def test_scheduler_storage_errors_are_generic_and_retried(self):
        d=self.d;d._panel_name=None;d.settings=None
        d.activity_store=Mock()
        d.activity_store.poll_due.side_effect=[RuntimeError("synthetic private exception"),RuntimeError("other private exception"),[]]
        d._poll_activity();d._poll_activity()
        d._status.assert_called_once_with("Activity check or notification could not be confirmed. Open Activity to review; retrying.")
        self.assertEqual(d.root.after.call_count,2)
        d._poll_activity()
        d._status.assert_called_with("Activity checks restored. Open Activity to review any due reminders.")
        self.assertEqual(d.root.after.call_count,3)
        self.assertFalse(d._activity_faulted)
    def test_notification_failure_keeps_due_state_and_no_duplicate(self):
        from datetime import datetime,timezone,timedelta
        d=self.d;d._panel_name=None;d.settings=None
        key=d.activity_store.create("Synthetic due reminder",datetime.now(timezone.utc)-timedelta(seconds=1))
        d._status.side_effect=[RuntimeError("private notification error"),None,None]
        d._poll_activity()
        self.assertTrue(d._activity_faulted)
        events=d.activity_store.snapshot()[1]
        self.assertEqual(sum(e["kind"]=="reminder" and e["status"]=="due" for e in events),1)
        d._status.assert_called_with("Activity check or notification could not be confirmed. Open Activity to review; retrying.")
        d._poll_activity()
        self.assertFalse(d._activity_faulted)
        self.assertEqual(sum(e["kind"]=="reminder" and e["status"]=="due" for e in d.activity_store.snapshot()[1]),1)
if __name__=="__main__":unittest.main()
