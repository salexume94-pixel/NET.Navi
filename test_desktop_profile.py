import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from desktop_profile import DesktopProfile,ProfileError

def enc(raw):return b"TEST"+bytes(x^171 for x in raw)
def dec(raw):
    if not raw.startswith(b"TEST"):raise ValueError()
    return bytes(x^171 for x in raw[4:])
class Tests(unittest.TestCase):
    def test_separate_default_persistence_and_validation(self):
        with TemporaryDirectory() as d:
            p=DesktopProfile(d,enc,dec)
            self.assertEqual(p.name(),"Owner")
            self.assertFalse(p.path.exists())
            self.assertEqual(p.set_name("Sample Owner"),"Sample Owner")
            self.assertNotIn(b"Sample Owner",p.path.read_bytes())
            self.assertEqual(DesktopProfile(d,enc,dec).name(),"Sample Owner")
            prior=p.path.read_bytes()
            for bad in ("", "bad\nname", "X"*49, "a@b.com", " a ", "/command"):
                with self.assertRaises(ValueError):p.set_name(bad)
                self.assertEqual(p.path.read_bytes(),prior)
    def test_corruption_fails_closed(self):
        with TemporaryDirectory() as d:
            p=DesktopProfile(d,enc,dec);p.path.parent.mkdir();p.path.write_bytes(b"corrupt")
            with self.assertRaises(ProfileError):p.name()
            with self.assertRaises(ProfileError):p.set_name("Fresh")
            self.assertEqual(p.path.read_bytes(),b"corrupt")
if __name__=="__main__":unittest.main()
