"""Unit tests for partialdup.py.

    python -m unittest test_partialdup -v

No Stash, no network, no heavy deps required for the Phase-1 tests — they cover
dispatch, the result-encoding contract, and config persistence against a
throwaway SQLite DB (PDC_DB env override). Fingerprint/align/classify tests are
added alongside those features in later phases.
"""

import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

# Use a throwaway DB so tests never touch the real index.
_TMP_DB = os.path.join(tempfile.gettempdir(), "test_partialdup.sqlite")
os.environ["PDC_DB"] = _TMP_DB

import partialdup  # noqa: E402


def _run_main(input_dict, *, as_stash=True, server_connection=None):
    """Feed a payload to main() and return the decoded {"output", "error"} dict."""
    payload = {"args": input_dict} if as_stash else dict(input_dict)
    if as_stash and server_connection is not None:
        payload["server_connection"] = server_connection
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    with patch.object(partialdup.sys, "stdin", stdin), \
         patch.object(partialdup.sys, "stdout", stdout):
        try:
            partialdup.main()
        except SystemExit:
            pass
    return json.loads(stdout.getvalue())


class DispatchTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(_TMP_DB):
            os.remove(_TMP_DB)
        partialdup._SERVER_CONNECTION = None

    def test_check_returns_version(self):
        res = _run_main({"action": "check"})
        self.assertIsNone(res["error"])
        self.assertEqual(res["output"]["version"], partialdup.VERSION)
        self.assertEqual(res["output"]["plugin"], partialdup.PLUGIN_ID)
        self.assertIn("deps", res["output"])
        self.assertIn("requests", res["output"]["deps"])

    def test_missing_action(self):
        res = _run_main({})
        self.assertIsNotNone(res["error"])
        self.assertIn("missing 'action'", res["error"])

    def test_unknown_action(self):
        res = _run_main({"action": "nope"})
        self.assertIsNotNone(res["error"])
        self.assertIn("unknown action", res["error"])

    def test_empty_stdin(self):
        stdout = io.StringIO()
        with patch.object(partialdup.sys, "stdin", io.StringIO("")), \
             patch.object(partialdup.sys, "stdout", stdout):
            try:
                partialdup.main()
            except SystemExit:
                pass
        res = json.loads(stdout.getvalue())
        self.assertEqual(res["error"], "empty stdin")

    def test_scan_requires_server_connection(self):
        partialdup._SERVER_CONNECTION = None
        res = _run_main({"action": "scan"})
        self.assertIsNotNone(res["error"])
        self.assertIn("server_connection", res["error"])

    def test_scan_status_default(self):
        res = _run_main({"action": "scan_status"})
        self.assertIsNone(res["error"])
        self.assertIn("worker_alive", res["output"])

    def test_results_empty(self):
        res = _run_main({"action": "results"})
        self.assertIsNone(res["error"])
        self.assertEqual(res["output"]["total"], 0)
        self.assertEqual(res["output"]["groups"], [])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(_TMP_DB):
            os.remove(_TMP_DB)

    def test_get_config_defaults(self):
        res = _run_main({"action": "get_config"})
        self.assertIsNone(res["error"])
        self.assertEqual(res["output"]["mode"], "hybrid")
        self.assertEqual(res["output"]["band_count"], 4)

    def test_set_config_roundtrip(self):
        res = _run_main({"action": "set_config",
                         "config": {"mode": "deep", "deep_interval_s": 1.0}})
        self.assertIsNone(res["error"])
        self.assertEqual(res["output"]["mode"], "deep")
        self.assertEqual(res["output"]["deep_interval_s"], 1.0)
        # Persisted across calls.
        res2 = _run_main({"action": "get_config"})
        self.assertEqual(res2["output"]["mode"], "deep")

    def test_set_config_rejects_unknown_key(self):
        res = _run_main({"action": "set_config", "config": {"bogus": 1}})
        self.assertIsNotNone(res["error"])
        self.assertIn("unknown config keys", res["error"])

    def test_set_config_rejects_bad_band_count(self):
        for bad in (1, 3, 5, 33):
            res = _run_main({"action": "set_config", "config": {"band_count": bad}})
            self.assertIsNotNone(res["error"], f"band_count={bad} should be rejected")
            self.assertIn("band_count", res["error"])
        # valid divisors accepted
        res = _run_main({"action": "set_config", "config": {"band_count": 8}})
        self.assertIsNone(res["error"])

    def test_set_config_rejects_bad_mode(self):
        res = _run_main({"action": "set_config", "config": {"mode": "turbo"}})
        self.assertIsNotNone(res["error"])
        self.assertIn("mode", res["error"])

    def test_reset_config_restores_defaults(self):
        _run_main({"action": "set_config",
                   "config": {"mode": "deep", "segment_hamming": 3}})
        res = _run_main({"action": "reset_config"})
        self.assertIsNone(res["error"])
        self.assertEqual(res["output"]["mode"], "hybrid")
        self.assertEqual(res["output"]["segment_hamming"], 7)
        # Persisted: a later get_config also sees the defaults.
        res2 = _run_main({"action": "get_config"})
        self.assertEqual(res2["output"]["mode"], "hybrid")


class HashTests(unittest.TestCase):
    def test_phash_deterministic(self):
        import numpy as np
        rng = np.random.default_rng(0)
        arr = rng.integers(0, 256, size=(32, 32)).astype("float64")
        h1 = partialdup._phash_from_gray32(arr)
        h2 = partialdup._phash_from_gray32(arr.copy())
        self.assertEqual(h1, h2)
        self.assertTrue(0 <= h1 <= partialdup._MASK64)

    def test_phash_robust_to_small_noise_and_sensitive_to_invert(self):
        import numpy as np
        from PIL import Image
        # A "natural-ish" image with low-frequency content across BOTH axes, so
        # the low-freq DCT coefficients are well-separated from the median and
        # bits are stable (a pure 1-D gradient is degenerate for pHash).
        y, x = np.mgrid[0:64, 0:64].astype("float64")
        base = (128 + 60 * np.sin(2 * np.pi * x / 64) + 50 * np.cos(2 * np.pi * y / 40)
                + 30 * np.sin(2 * np.pi * (x + y) / 50))
        base = np.clip(base, 0, 255).astype("uint8")
        h = partialdup._phash_pil(Image.fromarray(base, "L"))
        rng = np.random.default_rng(1)
        noised = np.clip(base + rng.normal(0, 4, base.shape), 0, 255).astype("uint8")
        hn = partialdup._phash_pil(Image.fromarray(noised, "L"))
        self.assertLessEqual(partialdup._hamming(h, hn), 8)   # robust to noise
        hi = partialdup._phash_pil(Image.fromarray(255 - base, "L"))
        self.assertGreater(partialdup._hamming(h, hi), 25)    # sensitive to invert

    def test_hamming(self):
        self.assertEqual(partialdup._hamming(0b1011, 0b1011), 0)
        self.assertEqual(partialdup._hamming(0b1011, 0b1000), 2)

    def test_bands(self):
        h = 0x123456789ABCDEF0
        bands = partialdup._bands(h, 4)
        self.assertEqual(len(bands), 4)
        self.assertEqual(bands, [0xDEF0, 0x9ABC, 0x5678, 0x1234])  # low → high
        for b in bands:
            self.assertTrue(0 <= b <= 0xFFFF)

    def test_signed_unsigned_roundtrip(self):
        for u in (0, 1, (1 << 63), (1 << 63) + 5, partialdup._MASK64):
            self.assertEqual(partialdup._s2u(partialdup._u2s(u)), u)
            self.assertTrue(-(1 << 63) <= partialdup._u2s(u) < (1 << 63))


class VttTests(unittest.TestCase):
    SAMPLE = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:30.000\n"
        "abc_sprite.jpg#xywh=0,0,160,90\n\n"
        "00:00:30.000 --> 00:01:00.000\n"
        "abc_sprite.jpg#xywh=160,0,160,90\n\n"
        "00:01:00.000 --> 00:01:30.000\n"
        "abc_sprite.jpg#xywh=320,0,160,90\n"
    )

    def test_parse_vtt(self):
        cues = partialdup._parse_vtt(self.SAMPLE)
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[0], (0.0, (0, 0, 160, 90)))
        self.assertEqual(cues[1], (30.0, (160, 0, 160, 90)))
        self.assertEqual(cues[2][0], 60.0)

    def test_vtt_ts(self):
        self.assertEqual(partialdup._vtt_ts("00:01:30.000"), 90.0)
        self.assertEqual(partialdup._vtt_ts("02:05.500"), 125.5)


def _find_ffmpeg():
    ff, _ = partialdup._ffmpeg_paths({"ffmpeg_path": os.environ.get("PDC_FFMPEG", "")})
    return ff


@unittest.skipUnless(_find_ffmpeg(), "ffmpeg not available")
class FfmpegTimelineTests(unittest.TestCase):
    def test_deep_timeline_on_synthetic_video(self):
        import subprocess
        ff = _find_ffmpeg()
        vid = os.path.join(tempfile.gettempdir(), "pdc_testsrc.mp4")
        # 10s deterministic test pattern, 30fps.
        subprocess.run(
            [ff, "-y", "-v", "error", "-f", "lavfi", "-i",
             "testsrc=size=320x240:rate=30:duration=10", "-pix_fmt", "yuv420p", vid],
            check=True,
        )
        try:
            tl = partialdup._ffmpeg_timeline(vid, 1.0, ff)
            self.assertGreaterEqual(len(tl), 8)        # ~10 frames @ 1/s
            self.assertEqual(tl[0][0], 0.0)
            for _, h in tl:
                self.assertTrue(0 <= h <= partialdup._MASK64)
            # Re-running is byte-stable → identical hashes.
            tl2 = partialdup._ffmpeg_timeline(vid, 1.0, ff)
            self.assertEqual([h for _, h in tl], [h for _, h in tl2])
        finally:
            if os.path.exists(vid):
                os.remove(vid)


def _mkframes(n, seed):
    """A pool of n distinct pseudo-random 64-bit 'frame' hashes."""
    import numpy as np
    rng = np.random.default_rng(seed)
    return [int(x) for x in rng.integers(0, 1 << 64, size=n, dtype="uint64")]


def _segs(hashes, spacing=2.0):
    return [(i, i * spacing, h) for i, h in enumerate(hashes)]


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(partialdup.DEFAULT_CONFIG)
        self.vocab = _mkframes(200, seed=42)  # shared "frame" pool
        self.A = self.vocab[0:60]

    def test_duplicate_identical(self):
        res = partialdup._match_pair(_segs(self.A), _segs(self.A[:]), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res["level"], "DUPLICATE")

    def test_duplicate_reencode_bitflips(self):
        # Flip 2 bits per frame (Hamming 2 <= segment_hamming) — still DUPLICATE.
        b = [h ^ 0b11 for h in self.A]
        res = partialdup._match_pair(_segs(self.A), _segs(b), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res["level"], "DUPLICATE")

    def test_part_contiguous_chunk(self):
        # B is a contiguous 30-frame cut out of the 60-frame A.
        b = self.vocab[20:50]
        res = partialdup._match_pair(_segs(self.A), _segs(b), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res["level"], "PART")
        self.assertEqual(len(res["ranges"]), 1)  # single contiguous run

    def test_cut_montage_reordered_chunks(self):
        # B = two chunks of A, reordered (montage).
        b = self.vocab[40:50] + self.vocab[10:20]
        res = partialdup._match_pair(_segs(self.A), _segs(b), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res["level"], "CUT")
        self.assertGreaterEqual(len(res["ranges"]), 2)

    def test_none_unrelated(self):
        b = _mkframes(40, seed=99)
        res = partialdup._match_pair(_segs(self.A), _segs(b), self.cfg)
        self.assertIsNone(res)

    def test_none_single_frame_overlap(self):
        # Only 1 shared frame → below min_run_segs → not a match.
        b = [self.vocab[5]] + _mkframes(30, seed=7)
        res = partialdup._match_pair(_segs(self.A), _segs(b), self.cfg)
        self.assertIsNone(res)

    def test_single_segment_duplicate(self):
        # Regression: two identical 1-segment scenes must classify (was dropped
        # by min_run_segs). _match_pair is called directly here (bypassing the
        # candidate floor) to assert the alignment/classify path is correct.
        h = self.vocab[3]
        res = partialdup._match_pair(_segs([h]), _segs([h]), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res["level"], "DUPLICATE")

    def test_candidate_pairs(self):
        seg_by_scene = {
            1: _segs(self.A),
            2: _segs(self.vocab[20:50]),   # shares 30 frames with 1 → candidate
            3: _segs(_mkframes(40, seed=123)),  # unrelated → not a candidate
        }
        pairs = partialdup._candidate_pairs(seg_by_scene, self.cfg)
        self.assertIn((1, 2), pairs)
        self.assertNotIn((1, 3), pairs)
        self.assertNotIn((2, 3), pairs)


class ApplyTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(_TMP_DB):
            os.remove(_TMP_DB)
        partialdup._SERVER_CONNECTION = {"Scheme": "http", "Port": 9999,
                                         "SessionCookie": {"Name": "s", "Value": "v"}}
        # Insert a PART group with two matched ranges.
        conn = partialdup._connect()
        for sid, title in ((10, "long"), (11, "clip")):
            conn.execute("INSERT INTO scenes (scene_id,title,path,duration,n_segments,mode,"
                         "file_hash,indexed_at) VALUES (?,?,?,?,?,?,?,0)",
                         (sid, title, f"/x/{sid}.mp4", 100, 10, "deep", f"h{sid}"))
        conn.execute("INSERT INTO groups (group_id,level,scene_a,scene_b,confidence,"
                     "coverage_a,coverage_b,runs_json,applied,created_at) "
                     "VALUES (1,'PART',10,11,0.95,0.3,1.0,?,0,0)",
                     (json.dumps([{"a_start": 20, "a_end": 40, "b_start": 0, "b_end": 20}]),))
        conn.commit()
        conn.close()

    def tearDown(self):
        partialdup._SERVER_CONNECTION = None

    def _fake_gql(self):
        calls = []

        def fake(sc, query, variables=None):
            calls.append((query, variables))
            if "findTags" in query:
                return {"findTags": {"tags": []}}            # force create
            if "tagCreate" in query:
                return {"tagCreate": {"id": "77"}}
            if "bulkSceneUpdate" in query:
                return {"bulkSceneUpdate": [{"id": "10"}]}
            if "sceneMarkerCreate" in query:
                return {"sceneMarkerCreate": {"id": "1"}}
            if "sceneUpdate" in query:
                return {"sceneUpdate": {"id": "11"}}
            return {}
        return fake, calls

    def test_apply_tags_marks_and_sets_applied(self):
        fake, calls = self._fake_gql()
        with patch.object(partialdup, "_gql_data", fake):
            res = _run_main({"action": "apply", "group_id": 1},
                            server_connection=partialdup._SERVER_CONNECTION)
        self.assertIsNone(res["error"], res["error"])
        out = res["output"]
        self.assertTrue(out["applied"])
        self.assertEqual(out["tag"], "PartialDup: Part")
        self.assertEqual(out["markers"], 1)
        # tag created, both scenes bulk-tagged, marker + custom field written.
        joined = " ".join(q for q, _ in calls)
        self.assertIn("tagCreate", joined)
        self.assertIn("bulkSceneUpdate", joined)
        self.assertIn("sceneMarkerCreate", joined)
        # group flagged applied in the DB.
        conn = partialdup._connect()
        applied = conn.execute("SELECT applied FROM groups WHERE group_id=1").fetchone()[0]
        conn.close()
        self.assertEqual(applied, 1)

    def test_apply_missing_group(self):
        fake, _ = self._fake_gql()
        with patch.object(partialdup, "_gql_data", fake):
            res = _run_main({"action": "apply", "group_id": 999},
                            server_connection=partialdup._SERVER_CONNECTION)
        self.assertIsNotNone(res["error"])
        self.assertIn("not found", res["error"])


class MatchScaleTests(unittest.TestCase):
    """Lock in the scaling fix: hybrid deep-confirms only the actual hits, not
    every candidate pair (the bug that made large scans never finish)."""

    def setUp(self):
        if os.path.exists(_TMP_DB):
            os.remove(_TMP_DB)
        self.vocab = _mkframes(100, seed=7)

    def _insert(self, conn, sid, frames, mode="fast"):
        conn.execute(
            "INSERT OR REPLACE INTO scenes (scene_id,file_hash,title,path,duration,"
            "n_segments,mode,indexed_at) VALUES (?,?,?,?,?,?,?,0)",
            (sid, f"h{sid}|{mode}", f"s{sid}", f"/x/{sid}.mp4",
             len(frames) * 2, len(frames), mode))
        for idx, h in enumerate(frames):
            conn.execute("INSERT OR REPLACE INTO segments VALUES (?,?,?,?)",
                         (sid, idx, idx * 2.0, partialdup._u2s(h)))
        conn.commit()

    def test_acceleration_modes_and_checkpoint(self):
        before=partialdup.action_get_config({})
        self.assertEqual(before["acceleration"],"auto")
        with self.assertRaises(partialdup.PdcError):
            partialdup.action_set_config({"config":{"acceleration":"force"}})
        db=partialdup._connect()
        self.addCleanup(db.close)
        cfg=partialdup._get_config(db)
        for mode in ("cpu","off","auto"):
            self.assertEqual(partialdup.action_set_config({"config":{"acceleration":mode}})["acceleration"],mode)
            self.assertEqual(partialdup._get_config(db),cfg)

    def test_budget_guards(self):
        g=1024**3
        self.assertEqual(partialdup._budget((8,5*g,1,1,0,0)),(2,2))
        for metrics in [None,(2,4*g,0,0,0,0),(8,g//2,0,0,0,0),(8,5*g,9,0,0,0),
                        (8,5*g,0,30,0,0),(8,5*g,1,1,4,0),(8,5*g,1,1,0,15)]:
            self.assertEqual(partialdup._budget(metrics)[1],1)

    def test_gpu_and_cpu_dispatch(self):
        import subprocess
        def report(pos):
            pass
        cmd=["ffmpeg","-v","error","-i","test","-vf","scale=32:32,format=gray","-f","rawvideo","pipe:1"]
        good=subprocess.CompletedProcess(cmd,0,b"x"*1024,b"")
        with patch.object(partialdup,"_run_decoder",return_value=good) as run, patch.object(
            partialdup,"_gpu",return_value=("cuda","0")) as probe:
            report.acceleration="auto"
            self.assertIs(partialdup._adaptive_run(cmd,60,report),good)
            used=run.call_args.args[0]
            self.assertEqual(used[used.index("-hwaccel")+1],"cuda")
            self.assertIn("hwdownload",used[used.index("-vf")+1])
            self.assertEqual(report.backend,"cuda")
            probe.reset_mock()
            report.acceleration="cpu"
            partialdup._adaptive_run(cmd,60,report)
            self.assertNotIn("-hwaccel",run.call_args.args[0])
            report.acceleration="off"
            partialdup._adaptive_run(cmd,60,report)
            self.assertEqual(run.call_args.args[0],cmd)
            probe.assert_not_called()

    def test_real_decode_fallback_and_parallel(self):
        import subprocess
        ff=partialdup._ffmpeg_paths()[0]
        if not ff:
            self.skipTest("FFmpeg required")
        db=partialdup._connect()
        self.addCleanup(db.close)
        cfg=partialdup._get_config(db)
        with tempfile.TemporaryDirectory() as td:
            paths=[]
            for sid in (1,2):
                path=os.path.join(td,str(sid)+".mp4")
                subprocess.run([ff,"-v","error","-f","lavfi","-i","testsrc2=size=128x96:rate=15",
                                "-t","8","-c:v","mpeg4",path],check=True)
                paths.append(path)
                self._insert(db,sid,self.vocab[:4])
                db.execute("UPDATE scenes SET path=? WHERE scene_id=?",(path,sid))
            db.commit()
            partialdup.action_set_config({"config":{"acceleration":"off"}})
            expected=partialdup._deep_segments(db,1,cfg,ff,{})
            self.assertEqual(len(expected),4)
            partialdup.action_set_config({"config":{"acceleration":"auto"}})
            progress=partialdup._decode_progress(db,1,8)
            with patch.object(partialdup,"_gpu",return_value=("vaapi","/missing-render-device")):
                frames=partialdup._ffmpeg_timeline(paths[0],2,ff,report=progress)
                self.assertEqual(progress.backend,"cpu-fallback")
                self.assertEqual([(t,h) for _,t,h in expected],frames)
            partialdup.action_set_config({"config":{"acceleration":"cpu"}})
            cache={}
            est=partialdup.DecodeEstimate(db,[(1,2)],{})
            def deep(sid):
                return est.decode(sid,lambda:partialdup._estimated_segments(est,db,sid,cfg,ff,cache))
            with patch.object(partialdup,"_resources",return_value=(8,5*1024**3,1,1,0,0)):
                self.assertEqual(est.pair(db,1,2,cfg,ff,deep),(expected,expected))
                self.assertIsNone(est.future)
                self.assertEqual(est.fields()["pending_files"],0)
                with patch.object(partialdup,"_ffmpeg_timeline",side_effect=AssertionError):
                    self.assertEqual(est.pair(db,1,2,cfg,ff,deep),(expected,expected))

    def test_short_clip_and_timeout(self):
        import subprocess
        ff=partialdup._ffmpeg_paths()[0]
        if not ff:
            self.skipTest("FFmpeg required")
        with tempfile.TemporaryDirectory() as td:
            for d in (0.1,0.8):
                path=os.path.join(td,str(d)+".mp4")
                subprocess.run([ff,"-v","error","-f","lavfi","-i","testsrc2=size=128x96:rate=30",
                                "-t",str(d),"-c:v","mpeg4",path],check=True)
                def report(position):
                    pass
                report.duration=d
                samples=partialdup._ffmpeg_timeline(path,2,ff,report=report)
                self.assertEqual(len(samples),1)
                self.assertIsNone(partialdup._confirm_match(samples,samples,partialdup.DEFAULT_CONFIG))
        self.assertEqual(partialdup._decode_timeout({},12698),3205)
        self.assertEqual(partialdup._decode_timeout({},10),600)
        self.assertEqual(partialdup._decode_timeout({},100000),7200)

    def test_eta_unique(self):
        db=partialdup._connect()
        self.addCleanup(db.close)
        for i in range(1,6):
            self._insert(db,i,self.vocab[:20])
        eta=partialdup.DecodeEstimate(db,[(1,2),(2,3),(3,4),(1,5)],{5})
        self.assertEqual(eta.fields(),dict(pending_files=4,eta_seconds=None))
        with patch.object(partialdup.time,"perf_counter",side_effect=[0,5,5,10,10,15]):
            for sid in (1,2,3):
                eta.decode(sid,lambda:True)
        self.assertEqual(eta.fields(),dict(pending_files=1,eta_seconds=5))

    def test_targeted_retry(self):
        import reconfirm
        db=partialdup._connect()
        self.addCleanup(db.close)
        for i in range(1,5):
            self._insert(db,i,self.vocab[:20])
        partialdup._set_status(db,phase="done",started_at=123,running=False,confirm_failed=3)
        reconfirm.save_report(db,[[1,2],[1,3],[2,4]],{1:"timeout",4:"missing"},partialdup._get_config(db),False)
        st=partialdup.action_scan_status({})
        self.assertEqual([x["pairs"] for x in st["failed_files"]],[2,1])
        scenes=[dict(id=i,oshash="h"+str(i),path=f"/x/{i}.mp4") for i in (1,2,3)]
        with patch.object(partialdup,"_SERVER_CONNECTION",{"test":True}), patch.object(partialdup,"_spawn_worker",return_value=1):
            with self.assertRaises(partialdup.PdcError):
                partialdup.action_retry_failed(dict(scene_id=1,started_at=999))
            partialdup.action_retry_failed(dict(scene_id=1,started_at=123))
        with patch.object(partialdup,"_enumerate_scenes",return_value=scenes) as enum, patch.object(
            partialdup,"_ffmpeg_paths",return_value=("ffmpeg",None)),patch.object(
            partialdup,"_ffmpeg_timeline",return_value=list(enumerate(self.vocab[:20]))) as dec:
            reconfirm.retry({})
            enum.assert_called_once_with({},{1,2,3})
            self.assertEqual(dec.call_count,3)
        final=partialdup.action_scan_status({})
        self.assertEqual(final["confirm_failed"],1)
        self.assertEqual(final["failed_files"][0]["id"],4)
        self.assertEqual(db.execute("SELECT count(*) FROM groups").fetchone()[0],2)

    def test_atomic_results_and_active_filter(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        for sid in (1, 2, 3):
            self._insert(conn, sid, self.vocab[:20])
        cfg = dict(partialdup.DEFAULT_CONFIG, mode="fast")
        self.assertEqual(partialdup._match_and_classify(conn, cfg, active={1, 2}), 1)
        before = list(map(tuple, conn.execute("SELECT * FROM groups")))
        self.assertEqual(set(conn.execute("SELECT scene_a, scene_b FROM groups").fetchone()), {1, 2})
        with patch.object(partialdup, "_persist_group", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                partialdup._match_and_classify(conn, cfg)
        self.assertEqual(before, list(map(tuple, conn.execute("SELECT * FROM groups"))))

    def test_retry_and_skip(self):
        conn = partialdup._connect()
        partialdup._meta_set(conn, "deep_failed_files", ["h1"])
        partialdup._set_status(conn, scope="images", pairs_total=4321, images_total=100)
        conn.close()
        scenes = [dict(id=i, title="sample", oshash="h%d" % i, path="absent", duration=40)
                  for i in [1, 2, 3]]
        def fake_index(conn, scene, kind, *args):
            if kind == "fast" or scene["id"] == 3:
                raise ValueError("unavailable")
            self._insert(conn, scene["id"], self.vocab[:20], "deep")
            return 20
        with patch.object(partialdup, "_enumerate_scenes", return_value=scenes), \
             patch.object(partialdup, "_index_scene", side_effect=fake_index), \
             patch.object(partialdup, "_ffmpeg_paths", return_value=("ffmpeg", None)), \
             patch.object(partialdup, "_get_config", return_value=dict(partialdup.DEFAULT_CONFIG, mode="fast")):
            partialdup._worker_loop({})
        st = partialdup.action_scan_status({})
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["scope"], "video")
        self.assertNotIn("images_total", st)
        self.assertEqual(st["pairs_total"], 1)
        self.assertEqual(st["groups"], 1)
        self.assertEqual(st["errors"], 1)
        self.assertEqual(st["failures"][0]["id"], 3)

    def test_cancelled_worker_not_reported_running(self):
        conn = partialdup._connect()
        partialdup._set_status(conn, phase="enumerating", worker_pid=123, running=True)
        conn.close()
        with patch.object(partialdup, "_pid_alive", return_value=False):
            status = partialdup.action_scan_status({})
        self.assertFalse(status["running"])
        self.assertEqual(status["phase"], "interrupted")

    def test_one_vote_per_lower_segment(self):
        cfg = dict(partialdup.DEFAULT_CONFIG, min_candidate_segs=2)
        data = {1: _segs([11]), 2: _segs([11, 11, 11])}
        self.assertEqual(partialdup._candidate_pairs(data, cfg), [])
        data[1] = _segs([11, 11])
        self.assertEqual(partialdup._candidate_pairs(data, cfg), [(1, 2)])
        cfg["max_bucket"] = 4
        self.assertEqual(partialdup._candidate_pairs(data, cfg), [])

    def test_reconfirmation_requires_numpy_before_start(self):
        with patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 9999}), \
             patch.object(partialdup, "_get_config", return_value={"mode":"hybrid"}), \
             patch.object(partialdup, "_dep_available", return_value=False), \
             patch.object(partialdup, "_spawn_worker", side_effect=AssertionError):
            with self.assertRaisesRegex(partialdup.PdcError, "NumPy"):
                partialdup.action_reconfirm({})

    @unittest.skipUnless(_find_ffmpeg(), "ffmpeg not available")
    def test_live_decoder_progress(self):
        updates=[]
        cmd=[_find_ffmpeg(),"-v","error","-re","-f","lavfi","-i",
             "testsrc2=size=32x32:rate=5","-t","2.4","-f","null","-"]
        result=partialdup._run_decoder(cmd,10,updates.append)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(any(x and x>0 for x in updates))
        self.assertIsNone(updates[-1])

    def test_stopped_process_is_not_a_stash_pause(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        partialdup._set_status(conn, phase="enumerating", worker_pid=os.getpid(), running=True)
        with patch.object(partialdup, "_process_paused", return_value=True):
            st = partialdup.action_scan_status({})
            self.assertTrue(st["external_pause"] and st["paused"] and st["worker_alive"])
            with self.assertRaises(partialdup.PdcError):
                partialdup.action_pause({"paused": False})

    def test_sample_isolation(self):
        with patch.object(partialdup, "PLUGIN_ID", "pdc_preview_016"):
            self.assertNotEqual(partialdup._db_path(), _TMP_DB)
            for op in ("delete_scenes", "transfer_metadata", "scan", "reset", "delete_images"):
                self.assertIn("Disabled", _run_main({"action": op})["error"])

    def test_preview_batches_and_isolation(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        partialdup._set_status(conn, phase="enumerating")
        res = partialdup._match_pair(_segs(self.vocab[:20]), _segs(self.vocab[:20]),
                                     partialdup.DEFAULT_CONFIG)
        preview = partialdup.Preview(conn)
        for i in range(1, 20):
            preview.add(i, i + 1, res, i, 50)
        self.assertEqual(partialdup.action_clusters({"preview": True})["count"], 0)
        preview.add(20, 21, res, 20, 50)
        cluster = partialdup.action_clusters({"preview": True})["clusters"][0]
        self.assertEqual(len(cluster["edges"]), 20)
        self.assertEqual(cluster["edges"][0]["runs"], res["ranges"])
        self.assertEqual(partialdup.action_clusters({})["count"], 0)
        preview.last -= 301
        preview.add(21, 22, res, 21, 50)
        self.assertEqual(partialdup.action_scan_status({})["preview_revision"], 21)
        partialdup._set_status(conn, phase="starting", started_at=1)
        self.assertEqual(partialdup.action_clusters({"preview": True})["count"], 0)

    def test_pause_resume_and_double_start(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        with self.assertRaises(partialdup.PdcError):
            partialdup.action_pause({"paused": True})
        partialdup._set_status(conn, phase="enumerating", worker_pid=os.getpid(), running=True)
        with patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 9999}):
            with self.assertRaises(partialdup.PdcError):
                partialdup.action_reconfirm({})
        self.assertTrue(partialdup.action_pause({"paused": True})["pause_pending"])

        def resume(_):
            self.assertTrue(partialdup.action_scan_status({})["paused"])
            partialdup.action_pause({"paused": False})

        with patch.object(partialdup.time, "sleep", side_effect=resume):
            partialdup._set_status(conn, scenes_done=1)
        st = partialdup.action_scan_status({})
        self.assertFalse(st.get("paused"))
        self.assertFalse(st["pause_pending"])
        self.assertEqual(st["scenes_done"], 1)

    def test_full_task_parks_releases_and_resumes(self):
        db = partialdup._connect()
        self.addCleanup(db.close)
        scenes = [dict(id=i, path=f"/x/{i}.mp4", oshash=f"h{i}") for i in range(1,5)]
        for scene in scenes:
            self._insert(db,scene["id"],self.vocab[:20])
        decoded = []
        def decode(conn,sid,cfg,ff,cache):
            if sid not in cache:
                decoded.append(sid)
                cache[sid]=_segs(self.vocab[:20])
                if len(decoded)==2:
                    partialdup.action_pause({"paused":True})
            return cache[sid]
        with patch.object(partialdup,"_SERVER_CONNECTION",{"Port":9999}), \
             patch.object(partialdup,"_enumerate_scenes",return_value=scenes), \
             patch.object(partialdup,"_index_scene",return_value=20) as index, \
             patch.object(partialdup,"_deep_segments",side_effect=decode), \
             patch.object(partialdup,"_ffmpeg_paths",return_value=("ff",None)), \
             patch.object(partialdup,"_native_settings",return_value={}):
            self.assertTrue(partialdup.action_task_scan({})["paused"])
            st=partialdup.action_scan_status({})
            self.assertTrue(st["parked"] and not st["worker_alive"])
            self.assertEqual(st["confirmed"],1)
            self.assertTrue(partialdup.action_task_scan({})["skipped"])
            partialdup.action_media_list(dict(kind="block",scene_ids=[4]))
            with patch.object(partialdup,"_spawn_worker",side_effect=OSError):
                with self.assertRaises(OSError):
                    partialdup.action_reconfirm(dict(resume=True))
            self.assertTrue(partialdup.action_scan_status({})["parked"])
            with patch.object(partialdup,"_spawn_worker",return_value=42) as spawn:
                partialdup.action_reconfirm(dict(resume=True))
                self.assertEqual(spawn.call_args.args[1],"resume_full")
            partialdup._worker_loop({},resume_full=True)
            st=partialdup.action_scan_status({})
            self.assertEqual(st["phase"],"done",st)
            self.assertEqual(index.call_count,4)
            self.assertEqual(decoded,[1,2,3])
            self.assertEqual(partialdup.action_results({})["total"],3)

    def test_ui_recheck_skips_changed_scenes_and_resumes(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        for i in (1, 2, 3):
            self._insert(conn, i, self.vocab[:20])
        partialdup._match_and_classify(conn, partialdup.DEFAULT_CONFIG)
        scenes = [dict(id=i, path=f"/x/{i}.mp4", oshash=f"h{i}" if i != 3 else "changed")
                  for i in (1, 2, 3)]
        with patch.object(partialdup, "_enumerate_scenes", return_value=scenes), \
             patch.object(partialdup, "_ffmpeg_paths", return_value=("ffmpeg", None)), \
             patch.object(partialdup, "_index_scene", side_effect=AssertionError), \
             patch.object(partialdup, "_deep_segments", side_effect=[
                 _segs(self.vocab[:20]), RuntimeError("interruption"), _segs(self.vocab[:20])]) as deep:
            partialdup._recheck({}, False)
            self.assertEqual(partialdup.action_scan_status({})["phase"], "error")
            partialdup._recheck({}, True)
            st = partialdup.action_scan_status({})
            self.assertEqual(st["phase"], "done", st)
            self.assertEqual(st["confirmed"], 1)
            self.assertEqual(deep.call_count, 3)
            self.assertEqual(st["groups"], 3)

    def test_review_parked_delete_and_exclude_then_resume(self):
        import reconfirm, sqlite3
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        for i in (1, 2, 3, 4):
            self._insert(conn, i, self.vocab[:20])
        partialdup._match_and_classify(conn, partialdup.DEFAULT_CONFIG)
        cp = _TMP_DB + ".reconfirm.sqlite"
        if os.path.exists(cp):
            os.remove(cp)
        partialdup._set_status(conn,phase="enumerating",worker_pid=os.getpid(),running=True,reconfirm=True)
        def decode(db,i,cfg,ff,cache):
            if i==2:
                partialdup.action_pause({"paused":True})
            return _segs(self.vocab[:20])
        with patch.object(partialdup, "_ffmpeg_paths", return_value=("ff",None)), \
             patch.object(partialdup, "_deep_segments", side_effect=decode):
            self.assertTrue(reconfirm.reconfirm(conn,{1,2,3,4},cp,owned=True)["paused"])
        st=partialdup.action_scan_status({})
        self.assertTrue(st["parked"] and st["paused"])
        self.assertEqual(st["confirmed"],1)
        partialdup.action_review(dict(kind="ignore",a=2,b=3))
        def fake(sc,q,v):
            if "mutation" in q:
                return {"sceneDestroy": True}
            return {"findScene":{"files":[dict(path="/x/4.mp4",fingerprints=[dict(type="oshash",value="h4")])]}}
        with patch.object(partialdup,"_SERVER_CONNECTION",{"Port":9999}),patch.object(partialdup,"_gql_data",fake):
            partialdup._meta_set(conn, "config", {"temporary_trash":False})
            self.assertEqual(partialdup.action_delete_scenes(dict(scene_ids=[4],trash=False))["deleted"],[4])
        partialdup._set_status(conn,phase="enumerating",worker_pid=os.getpid(),running=True,reconfirm=True)
        with patch.object(partialdup,"_ffmpeg_paths", return_value=("ff",None)), \
             patch.object(partialdup,"_deep_segments",return_value=_segs(self.vocab[:20])) as deep:
            reconfirm.reconfirm(conn,{1,2,3},cp,owned=True)
        self.assertEqual([x.args[1] for x in deep.call_args_list],[3])
        self.assertEqual(partialdup.action_scan_status({})["omitted"],4)
        self.assertEqual(partialdup.action_results({})["total"],2)
        self.assertFalse(conn.execute("SELECT 1 FROM groups WHERE scene_a=4 OR scene_b=4").fetchone())
        self.assertEqual(partialdup.action_history({})["ignored"],[[2,3]])

    def test_pause_before_the_first_checkpoint_unlocks_the_review(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        for i in (1, 2, 3, 4):
            self._insert(conn, i, self.vocab[:20])
        partialdup._match_and_classify(conn, partialdup.DEFAULT_CONFIG)
        scenes = [dict(id=i, path=f"/x/{i}.mp4", oshash=f"h{i}") for i in (1, 2, 3, 4)]
        def listed(*args):
            partialdup._meta_set(conn, "pause_for", partialdup._meta_get(conn, "scan_status")["started_at"])
            return scenes
        with patch.object(partialdup, "_enumerate_scenes", side_effect=listed), \
             patch.object(partialdup, "_ffmpeg_paths", return_value=("ff", None)), \
             patch.object(partialdup.time, "sleep", side_effect=AssertionError("waits instead of parking")):
            partialdup._recheck({}, False)
        st = partialdup.action_scan_status({})
        self.assertTrue(st["parked"] and st["paused"] and not st["worker_alive"], st)
        self.assertEqual(st["phase"], "shortlisting")
        partialdup.action_media_list(dict(kind="block", scene_ids=[3]))
        partialdup.action_media_list(dict(kind="restore", scene_ids=[3]))
        partialdup.action_review(dict(kind="ignore", a=2, b=3))
        def fake(sc, q, v):
            if "mutation" in q:
                return {"sceneDestroy": True}
            return {"findScene": {"files": [dict(path="/x/4.mp4", fingerprints=[dict(type="oshash", value="h4")])]}}
        with patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 9999}), patch.object(partialdup, "_gql_data", fake):
            partialdup._meta_set(conn, "config", {"temporary_trash": False})
            self.assertEqual(partialdup.action_delete_scenes(dict(scene_ids=[4], trash=False))["deleted"], [4])
        with patch.object(partialdup, "_enumerate_scenes", return_value=scenes[:3]), \
             patch.object(partialdup, "_ffmpeg_paths", return_value=("ff", None)), \
             patch.object(partialdup, "_deep_segments", return_value=_segs(self.vocab[:20])):
            partialdup._recheck({}, True)
        st = partialdup.action_scan_status({})
        self.assertEqual((st["phase"], st["running"]), ("done", False), st)
        self.assertEqual(partialdup.action_results({})["total"], 2)

    def test_a_replaced_worker_leaves_the_new_status_alone(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        def replaced(*args):
            partialdup._meta_set(conn, "scan_status", dict(running=True, phase="starting", started_at=9, worker_pid=None))
            raise partialdup.PdcError("Worker no longer owns this scan")
        with patch.object(partialdup, "_enumerate_scenes", side_effect=replaced):
            partialdup._recheck({}, True)
        self.assertEqual(partialdup._meta_get(conn, "scan_status")["phase"], "starting")

    def test_stash_false_is_not_deletion(self):
        db=partialdup._connect()
        self.addCleanup(db.close)
        self._insert(db,1,self.vocab[:20])
        with patch.object(partialdup,"_SERVER_CONNECTION",{"Port":9999}), \
             patch.object(partialdup,"_gql_data",return_value={"sceneDestroy":False}):
            self.assertEqual(partialdup.action_delete_scenes(dict(scene_ids=[1]))["deleted"],[])
        self.assertTrue(db.execute("SELECT 1 FROM scenes WHERE scene_id=1").fetchone())

    def test_zero_budget_and_positive_limit(self):
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        self._insert(conn, 1, self.vocab[:20])
        self._insert(conn, 2, self.vocab[5:15])
        for limit, expected in [(1, 0), (0, 1)]:
            cfg = partialdup.action_set_config({"config": {"max_deep_seconds": limit}})
            with patch.object(partialdup.time, "monotonic", side_effect=[0, 1000]), \
                 patch.object(partialdup, "_deep_segments", return_value=None):
                partialdup._match_and_classify(conn, cfg, ffmpeg="x")
            self.assertEqual(partialdup.action_scan_status({})["confirmed"], expected)
        with self.assertRaises(partialdup.PdcError):
            partialdup.action_set_config({"config": {"max_deep_seconds": -1}})

    def test_reconfirm_resume_without_indexing(self):
        import reconfirm
        conn = partialdup._connect()
        self.addCleanup(conn.close)
        frames = self.vocab[:20]
        for i in (1, 2, 3):
            self._insert(conn, i, frames, "deep" if i == 3 else "fast")
        partialdup._match_and_classify(conn, partialdup.DEFAULT_CONFIG)
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(partialdup, "_ffmpeg_paths", return_value=("ffmpeg", None)), \
             patch.object(partialdup, "_index_scene", side_effect=AssertionError):
            cp = os.path.join(tmp, "resume.sqlite")
            with patch.object(partialdup, "_deep_segments", side_effect=[
                    _segs(frames), _segs(frames), InterruptedError]):
                with self.assertRaises(InterruptedError):
                    reconfirm.reconfirm(conn, {1, 2, 3}, cp)
            self.assertEqual(conn.execute("SELECT count(*) FROM groups").fetchone()[0], 1)
            with patch.object(partialdup, "_deep_segments", return_value=_segs(frames)) as deep, \
                 patch.object(partialdup, "_candidate_pairs", side_effect=AssertionError):
                result = reconfirm.reconfirm(conn, {1, 2, 3}, cp)
                self.assertEqual(deep.call_count, 1)
                self.assertEqual(result, {"processed": 3, "failed": 0, "groups": 3})
            with self.assertRaises(ValueError):
                reconfirm.reconfirm(conn, {1, 2}, cp)

    def test_deep_confirm_only_hits(self):
        v = self.vocab
        conn = partialdup._connect()
        self._insert(conn, 1, v[0:20])                          # long
        self._insert(conn, 2, v[5:15])                          # contiguous chunk → HIT
        self._insert(conn, 3, [v[0], v[3], v[6], v[9], v[12]])  # scattered → candidate, not a hit
        conn.close()

        cfg = dict(partialdup.DEFAULT_CONFIG)
        cfg["mode"] = "hybrid"
        segmap = {1: _segs(v[0:20]), 2: _segs(v[5:15]),
                  3: _segs([v[0], v[3], v[6], v[9], v[12]])}
        seen = []

        def fake_deep(conn, sid, cfg, ffmpeg, cache):
            seen.append(sid)
            return segmap[sid]

        conn = partialdup._connect()
        with patch.object(partialdup, "_deep_segments", fake_deep):
            partialdup._match_and_classify(conn, cfg, None, ffmpeg="x")
        rows = conn.execute("SELECT scene_a, scene_b, level FROM groups").fetchall()
        conn.close()

        self.assertTrue(any({r[0], r[1]} == {1, 2} for r in rows), "1↔2 should be a group")
        # The crux: scene 3 (a non-hit candidate) must NOT be deep-fingerprinted.
        self.assertEqual(set(seen), {1, 2},
                         f"deep-confirmed {set(seen)}; expected only the hit's scenes {{1,2}}")

    def test_candidate_fanout_cap(self):
        # Each scene shares many segments with every other → without the top-K cap
        # this is a clique (n*(n-1)/2 pairs). Cap keeps it bounded.
        v = self.vocab
        conn = partialdup._connect()
        shared = v[0:10]
        for sid in range(1, 9):  # 8 scenes all sharing the same 10 frames
            self._insert(conn, sid, shared + _mkframes(5, seed=sid))
        seg_by_scene = partialdup._load_segments(conn)
        conn.close()
        cfg = dict(partialdup.DEFAULT_CONFIG)
        cfg["top_k_candidates"] = 3
        pairs = partialdup._candidate_pairs(seg_by_scene, cfg)
        # With K=3, each of 8 scenes keeps ≤3 partners → far fewer than the 28 clique pairs.
        for (lo, hi) in pairs:
            self.assertNotEqual(lo, hi)
        self.assertLessEqual(len(pairs), 8 * 3)


class ClusterTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(_TMP_DB):
            os.remove(_TMP_DB)
        self.conn = partialdup._connect()
        for sid, dur in [(100, 1200), (50, 600), (30, 180), (20, 90)]:
            self.conn.execute(
                "INSERT INTO scenes (scene_id,file_hash,title,path,duration,n_segments,"
                "mode,indexed_at) VALUES (?,?,?,?,?,?,?,0)",
                (sid, f"h{sid}", f"scene{sid}", f"/x/{sid}.mp4", dur, 10, "fast"))

        def g(a, b, level, conf):
            self.conn.execute(
                "INSERT INTO groups (level,scene_a,scene_b,confidence,coverage_a,"
                "coverage_b,runs_json,applied,created_at) VALUES (?,?,?,?,?,?,?,0,0)",
                (level, a, b, conf, 0.3, 1.0, "[]"))

        g(100, 50, "PART", 0.95)   # 100 contains 50
        g(100, 30, "PART", 0.90)   # 100 contains 30
        g(50, 20, "CUT", 0.70)     # 50 contains 20 (joins cluster transitively)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        partialdup._SERVER_CONNECTION = None

    def test_ignore_in_group_is_atomic_and_allows_new_matches(self):
        args = dict(kind="ignore_in_group", a=50, peers=[100, 20])
        for peers in ([100], [100, 30], [20, 20], [], [False]):
            with self.assertRaises(partialdup.PdcError):
                partialdup.action_review(dict(args, peers=peers))
        self.assertEqual(partialdup.action_history({})["ignored"], [])
        self.assertEqual(partialdup.action_review(args)["count"], 2)
        self.assertEqual(partialdup.action_history({})["ignored"], [[20,50],[50,100]])
        self.assertEqual(partialdup.action_media_list({})["items"], [])
        self.assertEqual(partialdup._clusters(self.conn)[0]["members"][0]["scene_id"], 30)
        with self.conn:
            self.conn.execute("INSERT INTO groups(level,scene_a,scene_b,confidence,runs_json) VALUES('CUT',50,30,0.8,'[]')")
        self.assertEqual(partialdup._clusters(self.conn)[0]["size"], 2)
        for peer in args["peers"]:
            partialdup.action_review(dict(kind="restore", a=peer, b=50))
        self.assertEqual(partialdup.action_results({})["total"], 4)

    def test_ignore_is_symmetric_survives_rebuild_and_can_be_restored(self):
        partialdup.action_review(dict(kind="ignore", a=20, b=50))
        self.assertEqual(partialdup.action_results({})["total"], 2)
        self.assertFalse(partialdup.action_review(dict(kind="ignore", a=50, b=20))["changed"])
        self.assertEqual(partialdup._clusters(self.conn)[0]["size"], 2)
        with self.conn:
            self.conn.execute("UPDATE groups SET scene_a=20,scene_b=50 WHERE scene_b=20")
        self.assertEqual(partialdup.action_results({"level":"CUT"})["total"], 0)
        self.assertEqual(partialdup.action_history({})["ignored"], [[20,50]])
        partialdup.action_review(dict(kind="restore",a=50,b=20))
        self.assertEqual(partialdup.action_results({})["total"], 3)
        self.assertEqual([x["kind"] for x in partialdup.action_history({})["events"]], ["restore","ignore"])

    def test_blacklist_across_groups_and_restore(self):
        partialdup.action_review(dict(kind="ignore", a=20, b=50))
        with self.conn:
            partialdup._meta_set(self.conn, "scan_status", dict(running=True, parked=True))
        partialdup.action_media_list(dict(kind="block", scene_ids=[100,100]))
        self.assertEqual(partialdup.action_media_list({})["items"][0]["scene_id"],100)
        self.assertEqual(partialdup.action_results({})["total"],0)
        self.assertFalse(partialdup.action_clusters({})["clusters"])
        with patch.object(partialdup,"_SERVER_CONNECTION",True), patch.object(partialdup,"_gql_data") as call:
            self.assertFalse(partialdup.action_delete_scenes(dict(scene_ids=[100]))["deleted"])
            call.assert_not_called()
        partialdup.action_media_list(dict(kind="restore",scene_ids=[100]))
        self.assertEqual(partialdup.action_results({})["total"],2)
        self.assertTrue(partialdup.action_scan_status({})["parked"])

    def test_blacklist_batch_is_atomic(self):
        with self.assertRaises(partialdup.PdcError):
            partialdup.action_media_list(dict(kind="block",scene_ids=[100,99999]))
        self.assertEqual(partialdup.action_media_list({})["items"],[])

    def test_cannot_ignore_transitive_pair(self):
        with self.assertRaises(partialdup.PdcError):
            partialdup.action_review(dict(kind="ignore",a=100,b=20))

    def test_selective_merge_and_stale_preview(self):
        partialdup._SERVER_CONNECTION = {"Port":9999}
        rows=[dict(id="50",title="Better",rating100=0,tags=[dict(id="2",name="New")]),
              dict(id="100",title="Keep",rating100=75,tags=[dict(id="1",name="Old")])]
        updates=[]
        def fake(sc,query,v):
            if "mutation" in query:
                updates.append(v["i"])
                return {"sceneUpdate":{"id":"100"}}
            return {"findScenes":{"scenes":rows}}
        with patch.object(partialdup,"_gql_data",fake):
            plan=partialdup.action_preview_merge(dict(a=50,b=100))
            self.assertFalse(updates)
            self.assertEqual(plan["changes"][-1]["after"],["Old","New"])
            for fields in [[], ["rename"], ["title","date"]]:
                with self.assertRaises(partialdup.PdcError):
                    partialdup.action_merge(dict(plan,fields=fields))
            with patch.object(partialdup,"PLUGIN_ID","pdc_preview_016"):
                with self.assertRaises(partialdup.PdcError):
                    partialdup.action_merge(dict(plan,fields=["title"]))
            partialdup.action_merge(dict(plan,fields=["tag_ids","rating100"]))
            self.assertEqual(updates,[dict(id="100",tag_ids=["1","2"],rating100=0)])
            rows[1]["title"]="Edited elsewhere"
            with self.assertRaisesRegex(partialdup.PdcError,"Metadata changed"):
                partialdup.action_merge(dict(plan,fields=["title"]))
            self.assertEqual(len(updates),1)
            self.assertEqual(partialdup.action_history({})["events"][0]["fields"],["tag_ids","rating100"])

    def test_cluster_parent_is_largest(self):
        cl = partialdup._clusters(self.conn)
        self.assertEqual(len(cl), 1)
        c = cl[0]
        self.assertEqual(c["parent"]["scene_id"], 100)   # longest by duration
        self.assertEqual(c["size"], 3)
        self.assertEqual({m["scene_id"] for m in c["members"]}, {50, 30, 20})
        lvl = {m["scene_id"]: m["level"] for m in c["members"]}
        self.assertEqual(lvl[20], "CUT")   # via its (50,20) edge

    def test_restore_without_hard_links(self):
        from pathlib import Path
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve() / "original.mp4"
            payload = target.with_suffix(".pdc-trash")
            payload.write_bytes(b"synthetic media")
            item = dict(path=str(target), identity=partialdup._file_identity(payload),
                        size=payload.stat().st_size)
            share = Mock(wraps=os)
            share.name = "posix"
            share.path = os.path
            share.link.side_effect = OSError("Hard links unavailable")
            with patch.object(partialdup, "os", share):
                partialdup._restore_payload(item, payload)
            share.link.assert_called_once()
            self.assertEqual(target.read_bytes(), b"synthetic media")
            self.assertFalse(payload.exists())

    def test_trash_review_and_restore(self):
        from pathlib import Path
        partialdup._SERVER_CONNECTION = {"Port":9999}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "video.mp4"
            src.write_bytes(b"clip")
            def fake(sc, query, variables):
                if "sceneDestroy" in query:
                    self.assertFalse(variables["i"]["delete_file"])
                    return {"sceneDestroy":True}
                return {"findScene":{"files":[{"path":str(src),"size":4}]},
                        "configuration":{"general":{"stashes":[{"path":str(root)}]}}}
            with patch.object(partialdup,"_gql_data",fake), patch.object(partialdup,"_bin_dir",return_value=root):
                with self.conn:
                    self.conn.execute("UPDATE scenes SET path=? WHERE scene_id=30",(str(src),))
                self.assertFalse(partialdup.action_delete_scenes(dict(scene_ids=[30],trash=False))["deleted"])
                self.assertEqual(partialdup.action_delete_scenes(dict(scene_ids=[30]))["deleted"],[30])
                self.assertFalse(src.exists())
                snapshot=partialdup.action_trash({})
                item=snapshot["items"][0]
                with self.assertRaises(partialdup.PdcError):
                    partialdup.action_trash(dict(kind="empty",token="stale"))
                src.write_bytes(b"new")
                restore=dict(kind="restore",key=item["key"],token=snapshot["token"])
                with self.assertRaises(partialdup.PdcError):
                    partialdup.action_trash(restore)
                self.assertEqual(src.read_bytes(),b"new")
                src.unlink()
                self.assertFalse(partialdup.action_trash(restore)["items"])
                self.assertEqual(src.read_bytes(),b"clip")
                def fail():
                    raise partialdup.PdcError("Rejected")
                with self.assertRaisesRegex(partialdup.PdcError,"Rejected"):
                    partialdup._destroy_with_trash("scene",30,str(src),fail)
                self.assertEqual(src.read_bytes(),b"clip")
                partialdup._destroy_with_trash("scene",30,str(src),lambda:None)
                snapshot=partialdup.action_trash({})
                self.assertFalse(partialdup.action_trash(dict(kind="empty",token=snapshot["token"]))["items"])
                self.assertFalse(Path(snapshot["items"][0]["stored"]).exists())

    def test_a_media_with_several_files_goes_and_comes_back_whole(self):
        from pathlib import Path
        partialdup._SERVER_CONNECTION = {"Port": 9999}
        for kind in ("image", "scene"):
            for sent_to_trash in (True, False):
                with self.subTest(kind=kind, trash=sent_to_trash), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve()
                    (root / "a").mkdir()
                    (root / "bin").mkdir()
                    twins = [root / "one.jpg", root / "a" / "two.jpg"]
                    kept = root / "kept.jpg"
                    for f in twins:
                        f.write_bytes(b"copy")
                    kept.write_bytes(b"larger copy")
                    def shown(path, md5):
                        return dict(path=str(path), size=path.stat().st_size if path.exists() else 4,
                                    fingerprints=[dict(type="md5", value=md5), dict(type="phash", value="p")])
                    files = {30: [shown(f, "x") for f in twins], 50: [shown(kept, "y")]}
                    many, one = ("findImages", "findImage") if kind == "image" else ("findScenes", "findScene")
                    held = "visual_files" if kind == "image" else "files"
                    accept, destroyed = [True], []
                    def fake(sc, q, v=None):
                        if "Destroy" in q:
                            if accept[0]:
                                destroyed.append(v["i"]["delete_file"])
                            return {"imagesDestroy": accept[0], "sceneDestroy": accept[0]}
                        if many in q:
                            return {many: {kind + "s": [{"id": str(i), held: files[i]} for i in v["ids"] if i in files]}}
                        return {one: {"id": v["id"], held: files[int(v["id"])]},
                                "configuration": {"general": {"stashes": [{"path": str(root)}]}}}
                    with self.conn:
                        partialdup._meta_set(self.conn, "config", {"temporary_trash": sent_to_trash})
                        for table in ("image_groups", "groups", "scenes"):
                            self.conn.execute("DELETE FROM " + table)
                        self.conn.execute("INSERT INTO image_groups VALUES(50,30,0,0)")
                        self.conn.execute("INSERT INTO groups(level,scene_a,scene_b) VALUES('DUPLICATE',50,30)")
                        self.conn.execute("INSERT INTO scenes(scene_id,path) VALUES(30,?)", (str(twins[0]),))
                    def delete(*ids):
                        ids = list(ids or (30,))
                        if kind == "image":
                            return partialdup.action_delete_images(dict(image_ids=ids, trash=sent_to_trash))
                        return partialdup.action_delete_scenes(dict(scene_ids=ids, trash=sent_to_trash))
                    def refused(code, *ids):
                        res = delete(*ids)
                        self.assertEqual([f["code"] for f in res["failed"] if 30 in f.values()], [code], res)
                        self.assertEqual([f.read_bytes() for f in twins], [b"copy"] * 2)
                        self.assertEqual(list((root / "bin").iterdir()), [])
                    with patch.object(partialdup, "_gql_data", fake), \
                         patch.object(partialdup, "_bin_dir", return_value=root / "bin"):
                        good = files[30]
                        files[30] = [good[0], shown(twins[1], "other")]
                        refused("different")
                        files[30] = [good[0], dict(good[1], fingerprints=[dict(type="phash", value="p")])]
                        refused("different")
                        files[30] = good
                        files[50].append(good[1])
                        refused("shared")
                        files[50].pop()
                        kept.rename(root / "elsewhere")
                        refused("no_copy")
                        (root / "elsewhere").rename(kept)
                        self.assertEqual(destroyed, [])
                        if not sent_to_trash:
                            self.assertEqual(delete()["deleted"], [30])
                            self.assertEqual(destroyed, [True])
                            continue
                        accept[0] = False
                        refused(None)                       # Stash says no: both files are back
                        accept[0] = True
                        twins[1].rename(root / "gone")
                        self.assertEqual(delete()["failed"][0]["code"], "missing")
                        self.assertTrue(twins[0].exists())
                        (root / "gone").rename(twins[1])
                        real, moves = os.rename, []
                        def breaks(a, b):
                            if str(b).endswith(".pdc-trash"):
                                moves.append(a)
                                if len(moves) == 2:
                                    raise OSError("disk")
                            return real(a, b)
                        with patch.object(partialdup.os, "rename", breaks):
                            refused(None)                   # the second move fails: the first is undone
                        self.assertEqual(delete()["deleted"], [30])
                        self.assertEqual(destroyed, [False])
                        self.assertFalse(any(f.exists() for f in twins))
                        self.assertEqual(kept.read_bytes(), b"larger copy")
                        bin_ = partialdup.action_trash({})
                        self.assertEqual([(x["parts"], x["ready"]) for x in bin_["items"]], [(2, True)] * 2)
                        restore = dict(kind="restore", key=bin_["items"][1]["key"], token=bin_["token"])
                        twins[1].write_bytes(b"new")        # one place is taken: nothing comes back
                        with self.assertRaises(partialdup.PdcError):
                            partialdup.action_trash(restore)
                        self.assertFalse(twins[0].exists())
                        self.assertEqual(twins[1].read_bytes(), b"new")
                        twins[1].unlink()
                        self.assertEqual(partialdup.action_trash(restore)["items"], [])
                        self.assertEqual([f.read_bytes() for f in twins], [b"copy"] * 2)

    def test_an_image_in_an_archive_is_left_alone(self):
        from pathlib import Path
        partialdup._SERVER_CONNECTION = {"Port": 9999}
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp).resolve() / "pack.zip"
            pack.write_bytes(b"zip")
            files = [dict(path=str(pack / "one.jpg"), size=4)]
            fake = lambda sc, q, v=None: {"findImage": {"visual_files": files},
                                          "configuration": {"general": {"stashes": [{"path": tmp}]}}}
            with patch.object(partialdup, "_gql_data", fake):
                with self.assertRaises(partialdup.Refused) as refusal:
                    partialdup._stage_media("image", 7)
            self.assertEqual(refusal.exception.code, "archive")
            self.assertEqual(pack.read_bytes(), b"zip")

    def test_delete_scenes_purges_index(self):
        partialdup._SERVER_CONNECTION = {"Scheme": "http", "Port": 9999,
                                         "SessionCookie": {"Name": "s", "Value": "v"}}
        seen = []

        def fake(sc, q, v=None):
            if "findScene" in q:
                return {"findScene": {"id": v["id"]}}
            seen.append(v["i"]["id"])
            return {"sceneDestroy": True}

        with patch.object(partialdup, "_gql_data", fake):
            partialdup._meta_set(self.conn,"config",{"temporary_trash":False})
            res = partialdup.action_delete_scenes({"scene_ids": [30, 20], "delete_file": True,"trash":False})
        self.assertEqual(set(res["deleted"]), {30, 20})
        self.assertEqual(res["failed"], [])
        self.assertEqual(set(seen), {"30", "20"})
        c2 = partialdup._connect()
        scenes = {r[0] for r in c2.execute("SELECT scene_id FROM scenes")}
        ngroups = c2.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
        c2.close()
        self.assertEqual(scenes, {100, 50})          # 30, 20 purged
        self.assertEqual(ngroups, 1)                 # only (100,50) survives

    def test_delete_scenes_requires_ids(self):
        partialdup._SERVER_CONNECTION = {"Port": 9999}
        res = _run_main({"action": "delete_scenes", "scene_ids": []},
                        server_connection=partialdup._SERVER_CONNECTION)
        self.assertIsNotNone(res["error"])
        self.assertIn("scene_ids", res["error"])


class ImageScanTests(unittest.TestCase):
    def test_hex_phash(self):
        self.assertEqual(partialdup._hex_phash("fefeca80808d2d2d"), 0xFEFECA80808D2D2D)
        self.assertIsNone(partialdup._hex_phash(None))
        self.assertIsNone(partialdup._hex_phash("nothex"))

    def test_popcount(self):
        import numpy as np
        out = partialdup._popcount64(np.array([0x0, 0xFF, 0xFFFFFFFFFFFFFFFF], dtype=np.uint64))
        self.assertEqual(list(int(x) for x in out), [0, 8, 64])

    def test_image_edges_bands(self):
        cfg = dict(partialdup.DEFAULT_CONFIG)
        cfg["image_dup_hamming"] = 4
        cfg["image_neighbour_hamming"] = 10
        imgs = [
            {"phash": 0x0},          # 0  A
            {"phash": 0x0},          # 1  B  (dup of A, d=0)
            {"phash": 0xFF},         # 2  C  (d(A)=8 -> neighbour)
            {"phash": 0x0F},         # 3  E  (d(A)=4 dup; d(C)=4 dup)
            {"phash": 0xFFFFFFFFFFFFFFFF},  # 4  D (far)
        ]
        dup, nb = partialdup._image_edges(imgs, cfg)
        self.assertTrue(all(d <= 4 for _a, _b, d in dup))
        self.assertTrue(all(d <= 10 for _a, _b, d in nb))
        self.assertGreaterEqual(len(nb), len(dup))
        # similar cluster = {A,B,C,E}; D excluded
        comps = partialdup._components(nb)
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0], {0, 1, 2, 3})
        self.assertNotIn(4, comps[0])

    def test_image_scan_beside_a_paused_video_scan(self):
        conn = partialdup._connect()
        for k in ("scan_status", "image_status", "image_summary"):
            conn.execute("DELETE FROM meta WHERE k=?", (k,))
        conn.execute("DELETE FROM image_groups")
        video = dict(scope="video", running=True, paused=True, phase="shortlisting",
                     worker_pid=os.getpid(), started_at=1)
        partialdup._meta_set(conn, "scan_status", video)
        images = [dict(id=i, title="", w=1, h=1, size=1, phash=p, gallery_ids=[])
                  for i, p in ((1, 0), (2, 1), (3, 2**64 - 1), (4, 2**64 - 1))]
        with patch.object(partialdup, "_enumerate_images", return_value=images), \
             patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 1}):
            out = partialdup.action_task_scan_images({})
        self.assertTrue(out["done"])
        self.assertEqual(out["summary"]["dup_pairs"], 2)
        self.assertEqual(partialdup._meta_get(conn, "scan_status"), video)
        st = partialdup.action_scan_status({})
        self.assertEqual((st["phase"], st["running"]), ("shortlisting", True))
        self.assertEqual((st["image"]["phase"], st["image"]["running"]), ("done", False))

        def gql(sc, query, variables=None):
            if "count" in query:
                return {"findImages": {"count": 9}}
            return {"findImages": {"images": [{"id": str(i)} for i in (1, 2, 3)]}}
        with patch.object(partialdup, "_gql_data", side_effect=gql), \
             patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 1}):
            r = partialdup.action_image_clusters({})
        self.assertEqual(r["count"], 1)  # image 4 is gone from Stash
        self.assertEqual((r["summary"]["pairs_left"], r["summary"]["library"]), (1, 9))  # its pair is dropped
        partialdup._set_image_status(conn, phase="img-matching", running=True, worker_pid=os.getpid())
        with patch.object(partialdup, "_SERVER_CONNECTION", {"Port": 1}):
            self.assertTrue(partialdup.action_task_scan_images({})["skipped"])
        partialdup.action_reset({"kind": "images"})
        self.assertFalse(partialdup._image_busy())
        self.assertEqual(partialdup._meta_get(conn, "scan_status"), video)
        for k in ("scan_status", "image_status", "image_summary"):
            conn.execute("DELETE FROM meta WHERE k=?", (k,))
        conn.execute("DELETE FROM image_groups")
        conn.commit(); conn.close()

    def test_scan_images_requires_server_connection(self):
        partialdup._SERVER_CONNECTION = None
        res = _run_main({"action": "scan_images"})
        self.assertIsNotNone(res["error"])
        self.assertIn("server_connection", res["error"])

    def test_delete_images_requires_ids(self):
        partialdup._SERVER_CONNECTION = {"Port": 9999}
        res = _run_main({"action": "delete_images", "image_ids": []},
                        server_connection=partialdup._SERVER_CONNECTION)
        partialdup._SERVER_CONNECTION = None
        self.assertIsNotNone(res["error"])
        self.assertIn("image_ids", res["error"])


class TaskLogTests(unittest.TestCase):
    def test_plog_protocol(self):
        import io
        buf = io.StringIO()
        with patch.object(partialdup.sys, "stderr", buf):
            partialdup._plog("i", "hello")
            partialdup._progress(0.5)
        out = buf.getvalue()
        self.assertIn("\x01i\x02hello\n", out)
        self.assertIn("\x01p\x020.5000\n", out)

    def test_task_scan_requires_server_connection(self):
        partialdup._SERVER_CONNECTION = None
        res = _run_main({"action": "task_scan"})
        self.assertIsNotNone(res["error"])
        self.assertIn("server_connection", res["error"])

    def test_task_scan_images_requires_server_connection(self):
        partialdup._SERVER_CONNECTION = None
        res = _run_main({"action": "task_scan_images"})
        self.assertIsNotNone(res["error"])
        self.assertIn("server_connection", res["error"])


if __name__ == "__main__":
    unittest.main()
