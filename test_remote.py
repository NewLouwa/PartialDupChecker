"""Synthetic fixtures only. Does not require a live Stash server or GPU."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess
import partialdup as p
import pdc_remote as r


class Remote(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.file=self.root/"short.mp4"
        self.file.write_bytes(b"fixture")
        self.addCleanup(setattr,r,"_backoff",r._backoff)
        r._backoff=0

    def test_private_settings(self):
        with patch.object(Path,"home",return_value=self.root), patch.dict(os.environ,{},clear=True):
            folder=self.root/".stash/plugin-data/partial_dup_checker/remote"
            folder.mkdir(parents=True)
            cfg=folder/"client.json"
            cfg.write_text(json.dumps({"url":"https://worker","root":str(self.root)}))
            self.assertEqual(r.connection_options(),("https://worker",folder,str(self.root)))
            cfg.write_text('{"url":"https://worker","root":"relative"}')
            with self.assertRaises(ValueError):
                r.connection_options()
            os.environ["PDC_REMOTE_URL"]="https://example.invalid"
            with self.assertRaises(KeyError):
                r.connection_options()

    def test_root(self):
        self.assertEqual(r.mapped(self.root,"short.mp4"),self.file.resolve())
        for s in ("","../short.mp4","/short.mp4","a//short.mp4","a/./short.mp4","a\\short.mp4"):
            with self.assertRaises((ValueError,OSError)):
                r.mapped(self.root,s)

    def test_symlink(self):
        link=self.root/"alias.mp4"
        try:
            link.symlink_to(self.file)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            r.mapped(self.root,"alias.mp4")

    def test_validation(self):
        payload=dict(interval=2,identity=r.identity(self.file))
        valid=dict(backend="cuda",protocol=r.PROTOCOL,identity=payload["identity"],hashes=[0,2**64-1])
        self.assertEqual(r.validate(valid,payload),[(0,0),(2,2**64-1)])
        for k,v in [("backend","cpu"),("protocol","v0"),("identity",[]),("hashes",[]),
                    ("hashes",[True]),("hashes",[-1]),("hashes",[2**64])]:
            with self.assertRaises(ValueError):
                r.validate(dict(valid,**{k:v}),payload)

    def test_remote_and_fallback(self):
        def progress(pos):
            pass
        progress.acceleration="remote"
        progress.duration=4
        with patch.object(r,"fetch",return_value=[(0,5),(2,8)]) as fetch, patch.object(
                p,"_run_decoder",return_value=subprocess.CompletedProcess([],0,b"x"*2048,b"")) as local:
            self.assertEqual(p._ffmpeg_timeline(str(self.file),2,"ffmpeg",60,progress),[(0,5),(2,8)])
            local.assert_not_called()
            fetch.side_effect=OSError("busy")
            for _ in range(2):
                self.assertEqual(len(p._ffmpeg_timeline(str(self.file),2,"ffmpeg",60,progress)),2)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(local.call_count,2)
            self.assertEqual(progress.backend,"cpu-fallback")

    def test_hevc_selection(self):
        def progress(pos):
            pass
        progress.duration=4
        progress.probe="ffprobe"
        with patch.object(r,"fetch",return_value=[(0,5),(2,8)]) as fetch, patch.object(
                p,"_run_decoder",return_value=subprocess.CompletedProcess([],0,b"x"*2048,b"")) as local:
            for codec in (b"h264",b"hevc"):
                progress.acceleration="remote-hevc"
                with patch("subprocess.run",return_value=subprocess.CompletedProcess([],0,codec,b"")):
                    p._ffmpeg_timeline(str(self.file),2,"ffmpeg",60,progress)
            local.assert_called_once()
            fetch.assert_called_once()
            with patch("subprocess.run",side_effect=OSError):
                self.assertFalse(r.hevc("file","ffprobe"))

    def test_remote_off_by_default(self):
        with patch.dict(os.environ,{"PDC_DB":str(self.root/"demo.sqlite")}):
            self.assertEqual(p.action_get_config({})["acceleration"],"auto")
            self.assertEqual(p.action_get_config({})["remote_access"],"shared")
            db=p._connect()
            try:
                initial=p._get_config(db)
                cfg=p.action_set_config({"config":{"acceleration":"remote"}})
                self.assertEqual(cfg["acceleration"],"remote")
                self.assertEqual(p._decode_progress(db,1,4).remote_access,"shared")
                p.action_set_config({"config":{"remote_access":"transfer"}})
                self.assertEqual(p._decode_progress(db,1,4).remote_access,"transfer")
                with self.assertRaises(p.PdcError):
                    p.action_set_config({"config":{"remote_access":"auto"}})
                self.assertEqual(p.action_get_config({})["acceleration"],"remote")
                self.assertEqual(initial,p._get_config(db))
            finally:
                db.close()

    def test_transfer_cleanup(self):
        import io, time
        from unittest.mock import Mock
        from remote import worker
        req=dict(name="clip.mp4",identity=r.identity(self.file),interval=2,
                 duration=4,timeout=60,protocol=r.PROTOCOL)
        with patch.dict(os.environ,{"PDC_TRANSFER_MIB":"0"}):
            with self.assertRaises(ValueError):
                worker.capacity(req)
        if os.name!="posix":
            self.skipTest("Worker uses Linux tmpfs")
        for data in (b"fixture",b"fi",b"changed"):
            with patch.object(worker,"available",return_value=True), patch.object(
                    worker.p,"_ffmpeg_timeline",side_effect=RuntimeError()) as decode:
                with self.assertRaises((ValueError,RuntimeError)):
                    worker.receive(req,io.BytesIO(data),Mock(),time.monotonic()+10)
                if data==b"fixture":
                    self.assertFalse(Path(decode.call_args.args[0]).exists())
                else:
                    decode.assert_not_called()
