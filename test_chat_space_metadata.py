import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from chat_spaces import ChatSpaces
from test_chat_space_mutations import protect, unprotect

class Metadata(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name); self.s=ChatSpaces(self.path,protect,unprotect)
        self.a=self.s.create(); self.b=self.s.create('Second')
    def info(self,i):
        return next(x for x in self.s.list_spaces() if x['id']==i)
    def saved(self):
        r=self.s.set_enabled(self.a,True)
        return self.s.append_if_current(self.a,r,'Help with Blender modeling for my project','Sure')
    def test_pin_restart_and_unpin(self):
        r=self.saved(); self.s.set_pinned(self.a,True)
        other=ChatSpaces(self.path,protect,unprotect)
        self.assertTrue(other.list_spaces()[0]['pinned']); self.assertFalse(self.info(self.b)['pinned'])
        self.assertEqual(other.snapshot(self.a)[1],r)
        other.set_pinned(self.a,False); self.assertFalse(self.info(self.a)['pinned'])
        self.assertEqual(self.s.snapshot(self.a)[2][0]['user'],'Help with Blender modeling for my project')
    def test_auto_title_uses_saved_topic(self):
        r=self.saved(); self.assertFalse(self.s.auto_title_if_current(self.a,r,'random confidential string'))
        self.assertTrue(self.s.auto_title_if_current(self.a,r)); self.assertEqual(self.info(self.a)['title'],'Blender and 3D modeling')
        self.assertEqual(self.info(self.b)['title'],'Second')
        self.assertEqual(self.s.snapshot(self.a)[1],r)
        self.assertFalse(self.s.auto_title_if_current(self.a,r))
        self.assertNotIn(b'Blender and 3D modeling',self.s.path.read_bytes())
    def test_off_and_stale_cannot_auto_name(self):
        r=self.s.snapshot(self.a)[1]
        self.assertFalse(self.s.auto_title_if_current(self.a,r))
        r=self.saved(); self.assertTrue(self.s.auto_title_if_current(self.a,r))
        off=self.s.set_enabled(self.a,False); self.assertEqual(self.info(self.a)['title'],'New Chat')
        self.assertFalse(self.s.auto_title_if_current(self.a,off)); self.s.set_enabled(self.a,True)
        self.assertFalse(self.s.auto_title_if_current(self.a,r))
    def test_manual_rename_even_generic_protected(self):
        r=self.saved(); self.s.rename(self.a,'New Chat')
        self.assertFalse(self.s.auto_title_if_current(self.a,r))
        self.s.rename(self.a,'My chosen title'); self.s.set_enabled(self.a,False)
        self.assertEqual(self.info(self.a)['title'],'My chosen title')
        with self.assertRaises(ValueError): self.s.rename(self.a,'password secret')
    def test_legacy_schema_no_loss(self):
        r=self.saved()
        old=json.loads(unprotect(self.s.path.read_bytes()))
        for value in old['spaces'].values(): value.pop('pinned'); value.pop('title_origin')
        self.s.path.write_bytes(protect(json.dumps(old).encode()))
        raw=self.s.path.read_bytes(); self.assertFalse(self.info(self.a)['pinned']); self.assertEqual(raw,self.s.path.read_bytes())
        self.s.set_pinned(self.a,True)
        self.assertEqual(self.s.snapshot(self.a)[1],r); self.assertEqual(self.info(self.b)['title'],'Second')
    def test_capacity_and_title_metadata_revoke_after_delete(self):
        r=self.saved(); self.s.auto_title_if_current(self.a,r)
        self.s.delete_turn(self.a,r,0)
        self.assertEqual(self.info(self.a)['title'],'New Chat')
    def test_atomic_pin_and_title_failure(self):
        r=self.saved(); raw=self.s.path.read_bytes()
        with patch('local_history.os.replace',side_effect=OSError('fake')):
            with self.assertRaises(OSError): self.s.set_pinned(self.a,True)
            with self.assertRaises(OSError): self.s.auto_title_if_current(self.a,r)
        self.assertEqual(raw,self.s.path.read_bytes())
    def test_secret_first_turn_does_not_title(self):
        r=self.s.set_enabled(self.a,True)
        self.assertIsNone(self.s.append_if_current(self.a,r,'Blender password: secret','ok'))
        self.assertFalse(self.s.auto_title_if_current(self.a,r))
        self.assertEqual(self.info(self.a)['title'],'New Chat')
if __name__=='__main__': unittest.main()
