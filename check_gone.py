"""Images and scenes deleted from Stash since the scan: Stash refuses a whole list for one missing ID."""
import json
import os
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import partialdup as p


def check():
    images, scenes, calls = {1, 2, 3, 5}, {11, 12, 14}, []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            q, v, out = req["query"], req["variables"], {}
            calls.append(q)
            kind, have = ("image", images) if "mage" in q else ("scene", scenes)
            lost = [i for i in v.get("ids") or [] if i not in have]
            if lost:
                out = {"errors": [{"message": f"{kind} with id {lost[0]} not found"}], "data": None}
            elif "ids" in v:
                out = {"data": {f"find{kind.capitalize()}s": {kind + "s": [{"id": str(i)} for i in v["ids"]]}}}
            elif "imagesDestroy" in q:
                images.difference_update(map(int, v["i"]["ids"]))
                out = {"data": {"imagesDestroy": True}}
            elif "sceneDestroy" in q:
                scenes.discard(int(v["i"]["id"]))
                out = {"data": {"sceneDestroy": True}}
            elif "id" in v:
                out = {"data": {"findScene": {"id": v["id"]} if int(v["id"]) in scenes else None}}
            elif "per_page:0" in q:
                out = {"data": {"findImages": {"count": len(images)}}}
            else:
                out = {"data": {a: {"id": i} if int(i) in have else None
                                for a, i in re.findall(r"(i\d+):find\w+\(id:(\d+)\)", q)}}
            body = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["PDC_DB"] = os.path.join(tmp, "index.sqlite")
        p._SERVER_CONNECTION = {"Scheme": "http", "Port": server.server_port}
        db = p._connect()
        with db:
            db.execute("DELETE FROM image_groups")
            db.executemany("INSERT INTO image_groups VALUES(?,?,0,0)", [(1, 2), (3, 4), (5, 6)])
            for s in (11, 12, 13, 14):
                db.execute("INSERT INTO scenes(scene_id,title,path,duration) VALUES(?,?,?,?)", (s, "", f"/{s}", s))
            for a, b in ((12, 11), (13, 11), (14, 13)):
                db.execute("INSERT INTO groups(level,scene_a,scene_b,confidence,coverage_b,runs_json) VALUES('PART',?,?,1,1,'[]')", (a, b))
        rows = lambda: [tuple(r) for r in db.execute("SELECT image_a,image_b FROM image_groups ORDER BY 1")]  # noqa: E731

        got = p.action_image_clusters({})
        assert got["count"] == 1 and got["summary"]["pairs_left"] == 1 and rows() == [(1, 2)], got
        calls.clear()
        assert p.action_image_clusters({})["count"] == 1 and not any("i1:" in q for q in calls)      # nothing missing: one list

        with db:
            db.execute("INSERT INTO image_groups VALUES(2,9,0,0)")
        got = p.action_delete_images({"image_ids": [9, 2], "delete_file": False})
        assert (got["deleted"], got["gone"], got["failed"]) == ([2], [9], []) and rows() == [] and images == {1, 3, 5}, got

        got = p.action_clusters({})
        assert got["count"] == 1 and got["clusters"][0]["parent"]["scene_id"] == 12 and got["clusters"][0]["size"] == 1, got
        assert db.execute("SELECT COUNT(*) FROM groups").fetchone()[0] == 3        # hidden, the index is the scan's
        got = p.action_delete_scenes({"scene_ids": [13, 14], "delete_file": False})
        assert (got["deleted"], got["gone"], got["failed"]) == ([14], [13], []) and scenes == {11, 12}, got

        try:
            p._merge_plan({"a": 11, "b": 13})
            raise AssertionError("merge accepted a missing scene")
        except p.PdcError as ex:
            assert "no longer available" in str(ex), ex
        db.close()
    server.shutdown()
    print("missing media OK")


if __name__ == "__main__":
    check()
