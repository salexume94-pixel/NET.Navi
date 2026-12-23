"""Dummy-data permission ledger tests; fake encryption only, no real files."""
import os, tempfile, unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from ella_permissions import PermissionSupervisor, PermissionErrorLocal
from test_chat_space_mutations import protect,unprotect

class Permissions(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.file=self.root/'reading.txt'; self.file.write_text('Example public study material.')
        self.s=PermissionSupervisor(self.root/'ledger',protect,unprotect)
        self.a='a'*32; self.b='b'*32
    def req(self,chat=None):return self.s.propose_read(self.file,chat or self.a)
    def test_no_read_before_approval_and_once_consumed(self):
        with patch('ella_permissions.os.open',side_effect=AssertionError('content open before approval')):
            r=self.req(); self.assertEqual(self.s.execute_read(r).status,'denied')
        self.assertEqual(self.s.matching_grants(r),[])
        g=self.s.decide(r,'once'); result=self.s.execute_read(r,g['grant_id'])
        self.assertEqual(result.status,'allowed'); self.assertEqual(result.text,'Example public study material.')
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        self.assertEqual(self.s.list_grants()[0]['state'],'consumed')
        self.assertNotIn(b'Example public study material.',self.s.path.read_bytes())
        self.assertNotIn(str(self.file).encode(),self.s.path.read_bytes())
    def test_deny_and_request_forgery(self):
        r=self.req(); g=self.s.decide(r,'deny')
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        r=self.req()
        with self.assertRaises(PermissionErrorLocal):self.s.decide(replace(r,action='shell'),'once')
        with self.assertRaises(PermissionErrorLocal):self.s.decide(r,'all')
    def test_conversation_grant_and_revocation(self):
        r=self.req(); g=self.s.decide(r,'conversation'); self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'allowed')
        r=self.req(self.b); self.assertEqual(self.s.matching_grants(r),[])
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        r=self.req();self.assertEqual(self.s.matching_grants(r)[0]['grant_id'],g['grant_id'])
        self.assertTrue(self.s.revoke(g['grant_id']))
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
    def test_standing_restart_and_file_identity(self):
        r=self.req(); g=self.s.decide(r,'standing'); self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'allowed')
        s2=PermissionSupervisor(self.root/'ledger',protect,unprotect)
        r=s2.propose_read(self.file,self.b)
        self.assertEqual(s2.matching_grants(r)[0]['grant_id'],g['grant_id'])
        self.file.write_text('Different material.')
        self.assertEqual(s2.execute_read(r,g['grant_id']).status,'denied')
        r=s2.propose_read(self.file,self.b); self.assertEqual(s2.matching_grants(r),[])
    def test_expiry(self):
        r=self.req();g=self.s.decide(r,'once',1)
        with patch('ella_permissions.time.time',return_value=g['expires']+1):
            self.assertEqual(self.s.matching_grants(r),[])
            self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
    def test_sensitive_content_and_path(self):
        self.file.write_text('password: fake example')
        r=self.req();g=self.s.decide(r,'once')
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        self.assertEqual(self.s.list_grants()[0]['state'],'consumed')
        p=self.root/'credential.txt';p.write_text('plain')
        with self.assertRaises(PermissionErrorLocal):self.s.propose_read(p,self.a)
    def test_size_and_symlink(self):
        self.file.write_bytes(b'a'*3501)
        with self.assertRaises(PermissionErrorLocal):self.req()
        self.file.write_text('sample')
        link=self.root/'alias.txt'
        try:link.symlink_to(self.file)
        except OSError:self.skipTest('symlink unsupported')
        with self.assertRaises(PermissionErrorLocal):self.s.propose_read(link,self.a)
    def test_corrupt_fail_closed(self):
        r=self.req();g=self.s.decide(r,'once');self.s.path.write_bytes(b'corrupt')
        self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        self.assertEqual(self.s.path.read_bytes(),b'corrupt')
    def test_once_failed_consume_write_cannot_read(self):
        r=self.req();g=self.s.decide(r,'once');raw=self.s.path.read_bytes()
        with patch('local_history.os.replace',side_effect=OSError('write failure')):
            self.assertEqual(self.s.execute_read(r,g['grant_id']).status,'denied')
        self.assertEqual(raw,self.s.path.read_bytes())
    def test_invalid_scope_duplicate_and_expiry(self):
        r=self.req()
        for bad in (0,False,999999999):
            with self.assertRaises(PermissionErrorLocal):self.s.decide(r,'once',bad)
        self.s.decide(r,'once')
        with self.assertRaises(PermissionErrorLocal):self.s.decide(r,'standing')
if __name__=='__main__':unittest.main()

class IdentityFields(unittest.TestCase):
    def fake(self, **changes):
        from types import SimpleNamespace
        fields=dict(st_dev=7,st_ino=1234,st_size=20,st_mtime_ns=5000,st_ctime_ns=6000,st_birthtime_ns=4000)
        fields.update(changes); return SimpleNamespace(**fields)

    def test_windows_birthtime_not_deprecated_ctime(self):
        from ella_permissions import _identity
        a=self.fake(); b=self.fake(st_ctime_ns=6250)
        self.assertEqual(_identity(a,windows=True),_identity(b,windows=True))
        self.assertNotEqual(_identity(a,windows=False),_identity(b,windows=False))
        self.assertNotEqual(_identity(a,windows=True),_identity(a,windows=False))

    def test_windows_all_identity_fields_remain_exact(self):
        from ella_permissions import _identity
        expected=_identity(self.fake(),windows=True)
        for field,value in (('st_dev',8),('st_ino',1235),('st_size',21),('st_mtime_ns',5001),('st_birthtime_ns',4001)):
            with self.subTest(field=field):
                self.assertNotEqual(expected,_identity(self.fake(**{field:value}),windows=True))

    def test_windows_no_birthtime_fallback(self):
        from ella_permissions import _identity
        missing=self.fake();del missing.st_birthtime_ns
        for value in (missing,self.fake(st_birthtime_ns=None),self.fake(st_birthtime_ns=0),self.fake(st_birthtime_ns=4000.0),self.fake(st_ino=0)):
            with self.assertRaises(PermissionErrorLocal):_identity(value,windows=True)

    def test_legacy_identity_cannot_match_windows_grant(self):
        from ella_permissions import _identity, ActionRequest, ACTION
        import time
        st=self.fake(st_ctime_ns=4000) # old timestamp even matches birthtime numerically
        legacy=list(_identity(st,windows=False))
        new=_identity(st,windows=True)
        r=ActionRequest('b'*32,ACTION,'C:/reading.txt','a'*32,20,new)
        g=dict(state='active',expires=time.time()+60,action=ACTION,path=r.path,identity=legacy,scope='standing',chat_id=r.chat_id,request_id=r.request_id)
        self.assertFalse(PermissionSupervisor._matches(None,g,r))
        g['identity']=list(new)
        self.assertTrue(PermissionSupervisor._matches(None,g,r))
