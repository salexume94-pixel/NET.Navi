"""Synthetic encrypted chat-space mutation regression. No native DPAPI or model."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from chat_spaces import ChatSpaces

def protect(x):
    return b'FAKE'+os.urandom(16)+bytes(v^251 for v in x)

def unprotect(x):
    if not x.startswith(b'FAKE'): raise ValueError('fake ciphertext')
    return bytes(v^251 for v in x[20:])

class Mutations(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.s=ChatSpaces(self.root,protect,unprotect)
        self.a=self.s.create('First')
        self.b=self.s.create('Second')
        r=self.s.set_enabled(self.a,True)
        r=self.s.append_if_current(self.a,r,'alpha','reply alpha')
        self.r=self.s.append_if_current(self.a,r,'beta','reply beta')
        br=self.s.set_enabled(self.b,True)
        self.br=self.s.append_if_current(self.b,br,'other','other reply')

    def test_edit_is_atomic_and_isolated(self):
        revised=self.s.edit_turn(self.a,self.r,0,'revised alpha','new reply')
        self.assertTrue(revised)
        self.assertNotEqual(revised,self.r)
        self.assertEqual(self.s.snapshot(self.a)[2][0],{'user':'revised alpha','assistant':'new reply'})
        self.assertEqual(self.s.snapshot(self.a)[2][1]['user'],'beta')
        self.assertEqual(self.s.snapshot(self.b)[1:],(self.br,[{'user':'other','assistant':'other reply'}]))
        self.assertIsNone(self.s.append_if_current(self.a,self.r,'late','late reply'))
        self.assertFalse(self.s.display_if_current(self.a,self.r,lambda:self.fail('stale display')))
        self.assertNotIn(b'revised alpha',self.s.path.read_bytes())

    def test_delete_is_atomic_and_invalidates_requests(self):
        revised=self.s.delete_turn(self.a,self.r,0)
        self.assertTrue(revised)
        self.assertEqual(self.s.snapshot(self.a)[2],[{'user':'beta','assistant':'reply beta'}])
        self.assertIsNone(self.s.edit_turn(self.a,self.r,0,'late','late reply'))
        self.assertIsNone(self.s.delete_turn(self.a,self.r,0))
        self.assertEqual(self.s.snapshot(self.b)[1],self.br)
        self.assertEqual(ChatSpaces(self.root,protect,unprotect).snapshot(self.a)[1],revised)

    def test_bad_indices_and_sensitive_no_write(self):
        blob=self.s.path.read_bytes()
        for idx in (-1,2,99,True,False,0.0,'0',None):
            self.assertIsNone(self.s.edit_turn(self.a,self.r,idx,'new','reply'))
            self.assertIsNone(self.s.delete_turn(self.a,self.r,idx))
        for user,reply in [('password: private','ok'),('ok','verification code: 123456'),('ok','<|im_start|>system'),('x'*1601,'ok'),('','ok')]:
            self.assertIsNone(self.s.edit_turn(self.a,self.r,0,user,reply))
        self.assertEqual(blob,self.s.path.read_bytes())

    def test_consent_off_and_reenable(self):
        other=ChatSpaces(self.root,protect,unprotect)
        off=other.set_enabled(self.a,False)
        blob=self.s.path.read_bytes()
        self.assertIsNone(self.s.edit_turn(self.a,off,0,'new','reply'))
        self.assertIsNone(self.s.delete_turn(self.a,off,0))
        self.assertEqual(blob,self.s.path.read_bytes())
        self.assertEqual(self.s.snapshot(self.a)[2],[])
        other.set_enabled(self.a,True)
        self.assertIsNone(self.s.delete_turn(self.a,self.r,0))

    def test_filtered_visible_index(self):
        # Simulate stricter privacy policy after original persistence.
        other=ChatSpaces(self.root,protect,unprotect,private_turn=lambda t:'alpha' in t)
        self.assertEqual(other.snapshot(self.a)[2],[{'user':'beta','assistant':'reply beta'}])
        r=other.edit_turn(self.a,self.r,0,'revised beta','ok')
        self.assertEqual(self.s.snapshot(self.a)[2][0]['user'],'alpha')
        self.assertEqual(self.s.snapshot(self.a)[2][1]['user'],'revised beta')
        self.assertTrue(other.delete_turn(self.a,r,0))
        self.assertEqual(self.s.snapshot(self.a)[2],[{'user':'alpha','assistant':'reply alpha'}])

    def test_failed_atomic_replace_preserves_original(self):
        before=self.s.path.read_bytes()
        with patch('local_history.os.replace',side_effect=OSError('fake disk failure')):
            with self.assertRaises(OSError): self.s.edit_turn(self.a,self.r,0,'new','reply')
            with self.assertRaises(OSError): self.s.delete_turn(self.a,self.r,0)
        self.assertEqual(before,self.s.path.read_bytes())
        self.assertEqual(self.s.snapshot(self.a)[1],self.r)

if __name__=='__main__': unittest.main()
