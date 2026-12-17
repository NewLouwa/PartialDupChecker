"""Reconfirm indexed matches and cross-mode candidates without a library scan."""
import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import partialdup as p


def snapshot(db, active, cfg):
    scenes = [(i, h, path, mode, ts) for i, h, path, mode, ts in db.execute(
        "SELECT scene_id,file_hash,path,mode,indexed_at FROM scenes ORDER BY scene_id")
        if i in active]
    groups = [tuple(r) for r in db.execute(
        "SELECT group_id,scene_a,scene_b,applied,created_at FROM groups ORDER BY confidence DESC,group_id")]
    signature = json.dumps([p.VERSION, cfg, scenes, groups], sort_keys=True)
    return hashlib.sha256(signature.encode()).hexdigest(), scenes, groups


def save_inputs(cp, cfg, scenes, pairs):
    """Keep immutable file signatures so deliberate removals do not invalidate a job."""
    ids = {i for pair in pairs for i in pair}
    inputs = {str(i): [h, path] for i,h,path,mode,ts in scenes if i in ids}
    if len(inputs) != len(ids):
        raise ValueError("Missing indexed inputs")
    cp.execute("CREATE TABLE IF NOT EXISTS inputs(cfg TEXT, files TEXT)")
    cp.execute("DELETE FROM inputs")
    cp.execute("INSERT INTO inputs VALUES(?,?)", (json.dumps(cfg,sort_keys=True), json.dumps(inputs)))


def eligible_inputs(cp, cfg, scenes):
    row = cp.execute("SELECT cfg,files FROM inputs").fetchone()
    if not row or json.loads(row[0]) != cfg:
        raise ValueError("Confirmation settings changed. Restore the original settings to resume.")
    original = json.loads(row[1])
    return {i for i,h,path,mode,ts in scenes if original.get(str(i)) == [h,path]}


def reconfirm(db, active, checkpoint, owned=False):
    cfg = p._get_config(db)
    ffmpeg, _ = p._ffmpeg_paths(cfg)
    if not ffmpeg or cfg["mode"] != "hybrid" or not active:
        raise ValueError("Require FFmpeg, hybrid mode and active scene IDs")
    if not owned and p.action_scan_status({}).get("running"):
        raise RuntimeError("Another scan is running")
    token, scenes, groups = snapshot(db, active, cfg)
    modes = {s[0]: s[3] for s in scenes}
    if not modes:
        raise ValueError("No matching indexed scenes")
    with closing(sqlite3.connect(checkpoint)) as cp:
        cp.executescript("""
            CREATE TABLE IF NOT EXISTS job(token TEXT, pairs TEXT);
            CREATE TABLE IF NOT EXISTS cache(id INTEGER PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS result(a INTEGER,b INTEGER,data TEXT,PRIMARY KEY(a,b));
        """)
        job = cp.execute("SELECT token,pairs FROM job").fetchone()
        valid = set(modes)
        if job and owned and cp.execute("SELECT 1 FROM sqlite_master WHERE name='inputs'").fetchone():
            valid = eligible_inputs(cp, cfg, scenes)
        elif job and job[0] != token:
            raise ValueError("Checkpoint belongs to another snapshot. Use a new file.")
        pid = os.getpid()
        def status(**fields):
            p._set_status(db, **fields)

        def deep(i):
            row = cp.execute("SELECT data FROM cache WHERE id=?", (i,)).fetchone()
            if row:
                return json.loads(row[0])
            data = p._deep_segments(db, i, cfg, ffmpeg, {})
            with cp:
                cp.execute("INSERT INTO cache VALUES(?,?)", (i, json.dumps(data)))
            return data

        status(phase="shortlisting", running=True, worker_pid=pid, scope="video",
               started_at=p._meta_get(db, 'scan_status')['started_at'] if owned else time.time(),
               reconfirm=owned, preview_revision=0, finished_at=None, confirmation_stop=None,
               confirmed=0, confirm_total=0, deep_scenes=0, confirm_failed=0,
               shortlist_done=0, groups=len(groups))
        try:
            if job:
                pairs = json.loads(job[1])
            else:
                existing = {tuple(sorted((a, b))): applied for _, a, b, applied, _ in groups}
                pairs = [k for k, applied in existing.items()
                         if not applied and all(i in modes for i in k)]
                candidates = p._candidate_pairs(p._load_segments(db, set(modes)), cfg,
                    lambda i, n: status(shortlist_done=i, shortlist_total=n))
                pairs.extend((a, b) for a, b in candidates
                             if modes[a] != modes[b] and (a, b) not in existing)
                with cp:
                    cp.execute("INSERT INTO job VALUES(?,?)", (token, json.dumps(pairs)))
                    save_inputs(cp,cfg,scenes,pairs)
            ignored = set(map(tuple, db.execute("SELECT lo,hi FROM ignored_pairs")))
            blocked = {r[0] for r in db.execute("SELECT scene_id FROM ignored_media")}
            def skipped(a,b):
                return a in blocked or b in blocked or a not in valid or b not in valid or tuple(sorted((a,b))) in ignored

            done = cp.execute("SELECT count(*) FROM result").fetchone()[0]
            status(phase="confirming", confirm_total=len(pairs), confirmed=done,
                   checkpoint_ready=owned, deep_scenes=cp.execute("SELECT count(*) FROM cache").fetchone()[0])
            omitted = 0
            preview = p.Preview(db)
            failed = 0
            for n, (a, b) in enumerate(pairs, 1):
                if skipped(a,b):
                    omitted += 1
                    status(confirmed=max(done,n), omitted=omitted)
                    continue
                row = cp.execute("SELECT data FROM result WHERE a=? AND b=?", (a, b)).fetchone()
                if row:
                    res = json.loads(row[0])
                else:
                    x, y = deep(a), deep(b)
                    res = p._match_pair(x, y, cfg) if x and y else "failed"
                    with cp:
                        cp.execute("INSERT INTO result VALUES(?,?,?)", (a, b, json.dumps(res)))
                preview.add(a, b, res, n, len(pairs))
                failed += res == "failed"
                status(confirmed=max(done,n), confirm_failed=failed, omitted=omitted,
                       deep_scenes=cp.execute("SELECT count(*) FROM cache").fetchone()[0])

            with db:
                db.execute("BEGIN IMMEDIATE")
                if (p._meta_get(db, "scan_status").get("worker_pid") != pid or
                        snapshot(db, active, p._get_config(db))[0] != token):
                    raise RuntimeError("Index or settings changed. Results preserved.")
                for a, b, data in cp.execute("SELECT a,b,data FROM result"):
                    res = json.loads(data)
                    if res == "failed" or skipped(a,b):
                        continue
                    db.execute("DELETE FROM groups WHERE (scene_a=? AND scene_b=?) "
                               "OR (scene_a=? AND scene_b=?)", (a, b, b, a))
                    if res:
                        p._persist_group(db, a, b, res)
            count = db.execute("SELECT count(*) FROM groups WHERE NOT EXISTS (SELECT 1 FROM ignored_media WHERE scene_id IN (scene_a,scene_b)) AND NOT EXISTS (SELECT 1 FROM ignored_pairs WHERE lo=min(scene_a,scene_b) AND hi=max(scene_a,scene_b))").fetchone()[0]
            status(phase="done", running=False, finished_at=time.time(), groups=count)
            return {"processed": len(pairs), "failed": failed, "groups": count}
        except p.ConfirmationParked:
            return {"paused": True}
        except BaseException:
            if p._meta_get(db, "scan_status").get("worker_pid") == pid:
                status(phase="interrupted", running=False, finished_at=time.time())
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("active", type=Path, help="JSON array of current indexed video IDs")
    parser.add_argument("checkpoint", type=Path, help="Dedicated local SQLite file for this job")
    args = parser.parse_args()
    ids = json.loads(args.active.read_text(encoding="utf-8-sig"))
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        parser.error("Expected an array of integer scene IDs")
    if not Path(p._db_path()).is_file() or args.checkpoint.resolve() == Path(p._db_path()).resolve():
        parser.error("Set PDC_DB to an existing index and use a separate checkpoint")
    with closing(p._connect()) as conn:
        print(json.dumps(reconfirm(conn, set(ids), args.checkpoint)))
