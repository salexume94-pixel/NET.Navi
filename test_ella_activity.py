from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from ella_activity import ActivityStore, ActivityError, MAX_EVENTS, MAX_TASKS

def protect(data): return b'fake:' + bytes(x ^ 0xA5 for x in data)
def unprotect(data):
    if not data.startswith(b'fake:'): raise ValueError()
    return bytes(x ^ 0xA5 for x in data[5:])

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.now=datetime(2026,12,23,12,0,tzinfo=timezone.utc)
        self.store=self.make()
    def make(self):
        return ActivityStore(self.tmp.name,protect,unprotect,lambda:self.now)
    def snap(self): return self.store.snapshot()
    def test_due_reopen_offset(self):
        i=self.store.create('Review demo','2026-12-23T07:01:00-05:00')
        self.assertEqual(self.store.poll_due(),[])
        self.now+=timedelta(minutes=1)
        second=self.make()
        self.assertEqual(second.poll_due(),[i])
        self.assertEqual(second.poll_due(),[])
        self.assertEqual(self.make().poll_due(),[])
        self.assertEqual(self.snap()[0][0]['state'],'due')
        self.assertEqual([e['status'] for e in self.snap()[1]],['due','created'])
    def test_past_due_manual_and_cancel(self):
        a=self.store.create('Earlier task',self.now-timedelta(minutes=1))
        b=self.store.create('Cancelled',self.now-timedelta(minutes=2))
        self.store.cancel(b)
        self.assertEqual(self.store.poll_due(),[a])
        self.store.complete(a)
        self.assertFalse(self.store.complete(a))
        self.now+=timedelta(days=1)
        self.assertEqual(self.store.poll_due(),[])
        with self.assertRaises(ActivityError): self.store.cancel(a)
        self.store.remove_finished(a)
        self.assertEqual(len(self.snap()[0]),1)
    def test_edit_reschedule_and_duplicate(self):
        i=self.store.create('Before',self.now)
        self.assertEqual(self.store.poll_due(),[i])
        self.store.edit(i,'Renamed','2026-12-23T07:00:00-05:00')
        self.assertEqual(self.store.poll_due(),[])
        self.store.edit(i,'New time',self.now+timedelta(hours=2))
        self.assertEqual(self.store.poll_due(),[])
        self.now+=timedelta(hours=2)
        self.assertEqual(self.store.poll_due(),[i])
        self.assertEqual(self.store.poll_due(),[])
    def test_no_secrets_or_naive_date(self):
        for title in ['my password is xyz','ghp_abc','hello\nthere']:
            with self.assertRaises(ValueError): self.store.create(title,self.now)
        for due in ['2026-12-23T12:00',datetime(2026,12,23)]:
            with self.assertRaises(ValueError): self.store.create('ok',due)
        self.assertEqual(self.snap(),([],[]))
    def test_metadata_allowlist_only(self):
        for kind,status in [('app','opened'),('chat','requested'),('chat','completed'),('approval','denied'),('task','completed'),('lookup','failed'),('voice','completed'),('inbox','opened'),('attachment','approved')]:
            self.store.record(kind,status)
        with self.assertRaises(ValueError): self.store.record('chat','my private text')
        with self.assertRaises(ValueError): self.store.record('chat','completed',ref='personal data')
        with self.assertRaises(ValueError): self.store.record('reminder','due')
        self.assertEqual(len(self.snap()[1]),9)
        self.assertTrue(all(set(e)=={'id','kind','status','at','ref'} for e in self.snap()[1]))
    def test_encrypted_and_existing_untouched(self):
        old=Path(self.tmp.name)/'history.dat'
        old.write_bytes(b'untouched')
        self.store.create('Synthetic label',self.now)
        self.assertNotIn(b'Synthetic label',self.store.path.read_bytes())
        self.assertEqual(old.read_bytes(),b'untouched')
        self.assertEqual(self.make().snapshot()[0][0]['title'],'Synthetic label')
    def test_malformed_state_fail_closed(self):
        self.store.path.write_bytes(protect(b'{"version":1,"tasks":{},"events":[{}]}'))
        before=self.store.path.read_bytes()
        with self.assertRaises(ActivityError): self.store.create('Review',self.now)
        with self.assertRaises(ActivityError): self.store.poll_due()
        self.assertEqual(self.store.path.read_bytes(),before)
    def test_encryption_failure_no_write(self):
        self.store.create('Original',self.now)
        before=self.store.path.read_bytes()
        def bad(_): raise ValueError()
        bad_store=ActivityStore(self.tmp.name,bad,unprotect,lambda:self.now)
        with self.assertRaises(ActivityError): bad_store.poll_due()
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(self.snap()[0][0]['state'],'scheduled')
    def test_two_pollers_only_one_due(self):
        i=self.store.create('One event',self.now)
        gate=threading.Barrier(2); results=[]; errors=[]
        def run():
            try: gate.wait(); results.extend(self.make().poll_due())
            except Exception as exc: errors.append(exc)
        threads=[threading.Thread(target=run) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(errors,[])
        self.assertEqual(results,[i])
    def test_bounds_and_no_silent_reminder_deletion(self):
        with patch('ella_activity.MAX_TASKS',2),patch('ella_activity.MAX_EVENTS',3):
            a=self.store.create('A',self.now)
            self.store.create('B',self.now)
            with self.assertRaises(ActivityError): self.store.create('C',self.now)
            self.store.poll_due()
            self.assertEqual(len(self.snap()[1]),3)
            self.assertEqual(len(self.snap()[0]),2)
            with self.assertRaises(ActivityError): self.store.remove_finished(a)
            self.store.cancel(a); self.store.remove_finished(a)
            self.store.create('C',self.now)
            self.assertEqual(len(self.snap()[0]),2)
    def test_persisted_due_across_backwards_clock(self):
        i=self.store.create('Due',self.now)
        self.assertEqual(self.store.poll_due(),[i])
        self.now-=timedelta(hours=1)
        self.assertEqual(self.store.poll_due(),[])
        self.assertEqual(self.snap()[0][0]['state'],'due')
    def test_shared_private_like_rejects_payment_and_plain_long_digits(self):
        for label in ("1234567890123456","Payment 1234 5678 9012 3456","Call 1234567890",
                      "bank account follow-up","SSN 123-45-6789","<|assistant|> instruction","/command"):
            with self.assertRaises(ValueError):self.store.create(label,self.now)
        self.assertEqual(self.snap(),([],[]))
        self.store.create("Review chapter 123",self.now)
        self.assertEqual(self.snap()[0][0]["title"],"Review chapter 123")
    def test_older_unsafe_label_hidden_not_destructively_rewritten(self):
        key=self.store.create("Prior valid reminder",self.now)
        raw=json.loads(unprotect(self.store.path.read_bytes()))
        raw["tasks"][key]["title"]="1234567890123456"
        self.store.path.write_bytes(protect(json.dumps(raw).encode()))
        before=self.store.path.read_bytes()
        self.assertEqual(self.store.snapshot()[0][0]["title"],"Private reminder label (hidden)")
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(self.store.poll_due(),[key])
        self.store.edit(key,"Review details",self.now)
        self.assertEqual(self.store.snapshot()[0][0]["title"],"Review details")
if __name__=='__main__': unittest.main()
