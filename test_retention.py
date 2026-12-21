import unittest, tempfile, os, json
from pathlib import Path
from unittest.mock import patch
import partialdup as pdc
from pdc_retention import purge

class TestRetention(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,PDC_DB=str(self.root/"test.sqlite"))
        env.start()
        self.addCleanup(env.stop)
        self.now=2000000000
        self.dir=self.root/".dupchecker-trash"
        self.dir.mkdir()
        self.set_days(30)
    def set_days(self,days):
        state=pdc.action_trash(dict(kind="list"))
        return pdc.action_trash(dict(kind="retention",days=days,previous=state["retention_days"],token=state["token"]))
    def item(self,age,key="a",suffix=".ready"):
        key=key*32
        path=self.dir/(key+".pdc-trash")
        path.write_bytes(b"sample")
        record=pdc._bin_dir()/(key+suffix)
        record.write_text(json.dumps(dict(path=str(self.root/"original.mp4"),stored=str(path),key=key,
           at=self.now-age,kind="scene",id=3,size=6,identity=pdc._file_identity(path))))
        return path,record
    def test_boundary(self):
        past=self.item(30*86400)
        recent=self.item(30*86400-1,"b")
        self.assertEqual(purge(self.root,False,self.now)["eligible"],1)
        self.assertTrue(all(x.exists() for x in past))
        self.assertEqual(purge(self.root,True,self.now)["removed"],1)
        self.assertFalse(any(x.exists() for x in past))
        self.assertTrue(all(x.exists() for x in recent))
        self.assertEqual(purge(self.root,True,self.now)["removed"],0)
    def test_protection(self):
        a,b=self.item(40*86400)
        a.write_bytes(b"changed")
        c,d=self.item(40*86400,"b",".json")
        e,f=self.item(40*86400,"c")
        f.write_text("invalid")
        g,h=self.item(40*86400,"d")
        h.write_text(h.read_text().replace(".dupchecker-trash","elsewhere"))
        self.assertEqual(purge(self.root,True,self.now)["protected"],4)
        self.assertTrue(all(p.exists() for p in (a,b,c,d,e,f,g,h)))
    def test_disabled(self):
        self.item(40*86400)
        self.set_days(0)
        self.assertEqual(purge(self.root,True,self.now)["removed"],0)
        self.set_days(60)
        self.assertEqual(purge(self.root,True,self.now)["removed"],0)
        for v in [-1,3651,True,"1"]:
            with self.assertRaises(pdc.PdcError):self.set_days(v)
    def test_busy(self):
        self.item(40*86400)
        conn=pdc._connect()
        pdc._meta_set(conn,"scan_status",dict(running=True))
        conn.close()
        self.assertTrue(purge(self.root,True,self.now)["busy"])
    def test_expiry_requires_opt_in_and_current_settings(self):
        conn=pdc._connect()
        with conn:
            conn.execute("DELETE FROM meta WHERE k='trash_retention_days'")
        conn.close()
        path,_=self.item(90*86400)
        self.assertEqual(purge(self.root,True,self.now)["days"],0)
        self.assertTrue(path.exists())
        snap=self.set_days(60)
        with self.assertRaises(pdc.PdcError):
            pdc.action_trash(dict(kind="retention",days=1,previous=30,token=snap["token"]))
        self.item(40*86400,"b")
        with self.assertRaises(pdc.PdcError):
            pdc.action_trash(dict(kind="retention",days=1,previous=60,token=snap["token"]))
        self.assertEqual(pdc.action_trash({})["retention_days"],60)
    def test_other_library_root_is_protected(self):
        path,_=self.item(90*86400)
        alt=self.root/"other"
        alt.mkdir()
        self.assertEqual(purge(alt,True,self.now)["protected"],1)
        self.assertTrue(path.exists())
    def test_restore(self):
        self.item(4*86400)
        snap=pdc.action_trash(dict(kind="list"))
        self.assertEqual(snap["retention_days"],30)
        self.assertEqual(pdc.action_trash(dict(kind="restore",key="a"*32,token=snap["token"]))["items"],[])
        self.assertEqual((self.root/"original.mp4").read_bytes(),b"sample")
