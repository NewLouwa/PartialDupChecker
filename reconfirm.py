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


def checkpoint():
    return sqlite3.connect(Path(p._db_path()+".reconfirm.sqlite").resolve().as_uri()+"?mode=ro",uri=True)


def save_report(db,pairs,reasons,cfg,reuse):
    ids = {i for pair in pairs for i in pair}
    files = {str(i):[h,path] for i,h,path in db.execute("SELECT scene_id,file_hash,path FROM scenes") if i in ids}
    report = dict(pairs=pairs,files=files,cfg=cfg,reuse=reuse,
                  started=p._meta_get(db,"scan_status",{}).get("started_at"),
                  reasons={str(i):r for i,r in reasons.items() if i in ids})
    p._meta_set(db,"decode_report",report)


def report_for(db,st):
    report=p._meta_get(db,"decode_report",{})
    if report and report.get("started")==st.get("started_at"):
        return report if report["pairs"] else None
    if not st.get("reconfirm") or not st.get("confirm_failed"):
        return None
    # Import the completed 0.18 checkpoint without changing its cache.
    try:
        with closing(checkpoint()) as cp:
            pairs=[list(row) for row in cp.execute("SELECT a,b FROM result WHERE data=?", (json.dumps("failed"),))]
            ids={i for pair in pairs for i in pair}
            cfg,files=cp.execute("SELECT cfg,files FROM inputs").fetchone()
            reasons={str(i):("empty" if value=="[]" else "unknown") for i,value in
                     cp.execute("SELECT id,data FROM cache WHERE data IN ('[]','null')") if i in ids}
            if not reasons:
                return None
            log=Path(p._db_path()+".worker.log")
            if log.is_file():
                import re
                with log.open("rb") as f:
                    f.seek(max(0,log.stat().st_size-4000000))
                    for sid in re.findall(rb"deep-confirm scene (\d+) failed: ffmpeg timed out",f.read()):
                        if reasons.get(sid.decode())=="unknown":
                            reasons[sid.decode()]="previous_timeout"
            return dict(pairs=pairs,reasons=reasons,cfg=json.loads(cfg),reuse=True,
                        files={k:v for k,v in json.loads(files).items() if int(k) in ids})
    except (sqlite3.Error,OSError,ValueError,TypeError):
        return None


def rows(db,st):
    report=report_for(db,st)
    if not report:
        return []
    from collections import Counter
    counts=Counter(i for pair in report["pairs"] for i in pair)
    return [dict(id=int(i),name=Path(report["files"].get(i,[None,""])[1] or "").name,
                 reason=r,pairs=counts[int(i)]) for i,r in report["reasons"].items()]


def retry(sc):
    with closing(p._connect()) as db:
        request=p._meta_get(db,"retry_request")
        st=p._meta_get(db,"scan_status",{})
        if not request or not st.get("retrying") or st.get("phase")!="starting":
            return
        try:
            p._set_status(db,phase="confirming",worker_pid=os.getpid(),running=True)
            retry_pairs(db,sc,request)
        except Exception as exc:
            with db:
                p._meta_set(db,"scan_status",dict(request["previous"],retry_error=type(exc).__name__))
                p._meta_set(db,"retry_request",None)
            p._log("Retry stopped: "+type(exc).__name__)


def retry_pairs(db,sc,request):
    report=request["report"]
    selected=request["scene_id"]
    cfg=p._get_config(db)
    if any(cfg.get(k)!=v for k,v in report["cfg"].items()
           if k not in ("ffmpeg_timeout_s","ffmpeg_path","ffprobe_path")):
        raise ValueError("Settings changed")
    ffmpeg,_=p._ffmpeg_paths(cfg)
    if not ffmpeg:
        raise ValueError("FFmpeg unavailable")
    ids={int(i) for i in report["reasons"] if not selected or int(i)==selected}
    wanted=[pair for pair in report["pairs"] if ids.intersection(pair)]
    relevant={i for pair in wanted for i in pair}
    active=set()
    for scene in p._enumerate_scenes(sc,relevant):
        i=scene["id"]
        if i not in relevant:
            continue
        h,path=report["files"].get(str(i),[None,None])
        if path==scene["path"] and (h or "").startswith(p._file_hash(scene)+"|"):
            active.add(i)
    def allowed():
        blocked={r[0] for r in db.execute("SELECT scene_id FROM ignored_media")}
        excluded={tuple(r) for r in db.execute("SELECT lo,hi FROM ignored_pairs")}
        excluded.update(tuple(sorted(r)) for r in db.execute("SELECT scene_a,scene_b FROM groups WHERE applied"))
        unchanged={i for i,h,path in db.execute("SELECT scene_id,file_hash,path FROM scenes")
                   if i in active and report["files"].get(str(i))==[h,path]}
        return [pair for pair in wanted if set(pair)<=unchanged and not blocked.intersection(pair)
                and tuple(sorted(pair)) not in excluded]
    todo=allowed()
    if not todo:
        raise ValueError("No unchanged eligible pairs")
    cache={}
    if report["reuse"]:
        with closing(checkpoint()) as cp:
            for i in relevant-ids:
                row=cp.execute("SELECT data FROM cache WHERE id=?",(i,)).fetchone()
                if row and json.loads(row[0]):
                    cache[i]=json.loads(row[0])
    estimate=p.DecodeEstimate(db,todo,cache)
    results={}
    reasons=dict(report["reasons"])
    for n,(a,b) in enumerate(todo):
        p._set_status(db,confirmed=n,confirm_total=len(todo),**estimate.fields())
        def deep(i):
            if i not in cache:
                data=estimate.decode(i,lambda:p._estimated_segments(estimate,db,i,cfg,ffmpeg,cache))
                if not data:
                    reasons[str(i)]=p._failure_reason(db,i,data)
                else:
                    reasons.pop(str(i),None)
        estimate.pair(db,a,b,cfg,ffmpeg,deep)
        if cache[a] and cache[b]:
            results[a,b]=p._confirm_match(cache[a],cache[b],cfg)
    with db:
        db.execute("BEGIN IMMEDIATE")
        st=p._meta_get(db,"scan_status")
        if st.get("worker_pid")!=os.getpid() or p._get_config(db)!=cfg or allowed()!=todo:
            raise ValueError("Results changed")
        for (a,b),res in results.items():
            db.execute("DELETE FROM groups WHERE (scene_a=? AND scene_b=?) OR (scene_a=? AND scene_b=?)",(a,b,b,a))
            if res:
                p._persist_group(db,a,b,res)
        left=[pair for pair in report["pairs"] if tuple(pair) not in results]
        remaining={str(i) for pair in left for i in pair}
        for pair in left:
            if not any(str(i) in reasons for i in pair):
                reasons[str(pair[0])]="changed"
        report.update(pairs=left,started=st["started_at"],reasons={i:v for i,v in reasons.items() if i in remaining})
        db.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)",("decode_report",json.dumps(report)))
        db.execute("DELETE FROM meta WHERE k='retry_request'")
        p._set_status(db,phase="done",running=False,finished_at=time.time(),confirmed=len(todo),
                      confirm_failed=len(left),retrying=False,**estimate.fields())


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

        failures = {}
        def deep(i):
            row = cp.execute("SELECT data FROM cache WHERE id=?", (i,)).fetchone()
            if row:
                data = json.loads(row[0])
                if not data:
                    failures.setdefault(i,"empty" if data == [] else "unknown")
                return data
            data = estimate.decode(i,lambda: p._estimated_segments(estimate,db,i,cfg,ffmpeg,{}))
            if not data:
                failures[i] = p._failure_reason(db,i,data)
            with cp:
                cp.execute("INSERT INTO cache VALUES(?,?)", (i, json.dumps(data)))
            return data

        try:
            status(phase="shortlisting", running=True, worker_pid=pid, scope="video",
                   started_at=p._meta_get(db, 'scan_status')['started_at'] if owned else time.time(),
                   reconfirm=owned, preview_revision=0, finished_at=None, confirmation_stop=None,
                   confirmed=0, confirm_total=0, deep_scenes=0, confirm_failed=0,
                   shortlist_done=0, groups=len(groups))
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

            estimate = p.DecodeEstimate(db,(pair for pair in pairs if not skipped(*pair)),
                                        {r[0] for r in cp.execute("SELECT id FROM cache")})
            bad_pairs = []
            done = cp.execute("SELECT count(*) FROM result").fetchone()[0]
            status(phase="confirming", confirm_total=len(pairs), confirmed=done, **estimate.fields(),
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
                    x, y = estimate.pair(db,a,b,cfg,ffmpeg,deep)
                    res = p._confirm_match(x, y, cfg) if x and y else "failed"
                    with cp:
                        cp.execute("INSERT INTO result VALUES(?,?,?)", (a, b, json.dumps(res)))
                preview.add(a, b, res, n, len(pairs))
                if res == "failed":
                    bad_pairs.append([a,b])
                failed += res == "failed"
                status(confirmed=max(done,n), confirm_failed=failed, omitted=omitted, **estimate.fields(),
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
            if owned:
                for i, data in cp.execute("SELECT id,data FROM cache WHERE data IN ('[]','null')"):
                    failures.setdefault(i,"empty" if data=="[]" else "unknown")
                save_report(db,bad_pairs,failures,cfg,True)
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
