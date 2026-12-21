"""Local-only maintenance entry point. No Stash API credentials required."""
import argparse
import json
import math
from pathlib import Path
import re
import sqlite3
import time
import partialdup as pdc


def purge(root, apply=False, now=None):
    now = time.time() if now is None else now
    db = Path(pdc._db_path())
    if not db.is_file() or db.is_symlink():
        raise RuntimeError("DupChecker database unavailable")
    conn = sqlite3.connect(db.resolve().as_uri()+"?mode=rw", uri=True, timeout=3)
    conn.row_factory = sqlite3.Row
    result = dict(checked=0, eligible=0, removed=0, protected=0, days=0)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            days = result["days"] = pdc._retention_days(conn)
            if not days:
                return result
            row = conn.execute("SELECT v FROM meta WHERE k='scan_status'").fetchone()
            state = json.loads(row["v"]) if row else {}
            if state.get("running"):
                pid = state.get("worker_pid")
                if state.get("parked") or not pid or pdc._pid_alive(pid):
                    result["busy"] = True
                    if apply:
                        return result
            folder = root / ".dupchecker-trash"
            registry = Path(str(db)+".trash")
            if not registry.exists():
                return result
            if registry.resolve() != registry or folder.resolve() != folder:
                raise RuntimeError("Unsafe trash directory")
            for record in registry.iterdir():
                if record.suffix != ".ready":
                    result["protected"] += 1
                    continue
                result["checked"] += 1
                try:
                    if not re.fullmatch("[0-9a-f]{32}", record.stem) or record.is_symlink() or not record.is_file():
                        raise ValueError()
                    raw = record.read_bytes()
                    item = json.loads(raw)
                    stamp = item["at"]
                    payload = folder / (record.stem+".pdc-trash")
                    original = Path(item["path"])
                    if (item["key"] != record.stem or item["stored"] != str(payload)
                            or root not in original.parents or ".." in original.parts or folder in original.parents
                            or item["kind"] not in ("scene","image")
                            or type(stamp) not in (int,float) or not math.isfinite(stamp)
                            or not 0 < stamp <= now
                            or item["size"] != item["identity"][0]
                            or pdc._file_identity(payload) != item["identity"]):
                        raise ValueError()
                    if stamp+days*86400 > now:
                        continue
                    result["eligible"] += 1
                    if apply:
                        if record.is_symlink() or record.read_bytes()!=raw or pdc._file_identity(payload)!=item["identity"]:
                            raise ValueError()
                        payload.unlink()
                        record.unlink()
                        result["removed"] += 1
                except (KeyError,IndexError,TypeError,ValueError,OSError,pdc.PdcError):
                    result["protected"] += 1
        return result
    finally:
        conn.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--root", type=Path, default=Path("/data"),
                        help="Absolute library root containing .dupchecker-trash (default /data)")
    args=parser.parse_args()
    if not args.root.is_absolute() or args.root.resolve() != args.root or not args.root.is_dir():
        parser.error("Choose an existing, absolute library root without symlinks")
    print(json.dumps(purge(args.root, args.apply)))
