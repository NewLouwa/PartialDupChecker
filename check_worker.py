"""Exercise the detached worker against a loopback Stash fixture and synthetic video."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import partialdup as p


def check():
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "clip.webm")
        os.environ["PDC_DB"] = str(Path(tmp) / "index.sqlite")
        ffmpeg = p._ffmpeg_paths()[0]
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=176x100:rate=5", "-t", "40", "-c:v", "libvpx", path], check=True)

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                data = {"configuration": {"plugins": {}}}
                if "findScenes" in req["query"]:
                    data = {"findScenes": {"count": 2, "scenes": [
                        {"id": i, "files": [{"path": path, "duration": 40,
                         "fingerprints": [{"type": "oshash", "value": "test"}]}]} for i in [1, 2]]}}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"data": data}).encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            db = p._connect()
            for i in [1, 2]:
                db.execute("INSERT INTO scenes(scene_id,file_hash,path,n_segments,mode) VALUES(?,?,?,?,?)",
                           (i, "test|fast", path, 1, "fast"))
            db.execute("INSERT INTO groups(scene_a,scene_b,applied) VALUES(1,2,0)")
            db.commit()
            db.close()
            args = {"server_connection": {"Port": server.server_port}, "args": {"action": "reconfirm"}}
            proc = subprocess.run([sys.executable, p.__file__], input=json.dumps(args), text=True,
                                  capture_output=True, check=True, timeout=20)
            assert json.loads(proc.stdout)["output"]["started"], proc
            for _ in range(150):
                time.sleep(.2)
                st = p.action_scan_status({})
                if not st["running"]:
                    break
            server.shutdown()
            print(st)
            assert st["phase"] == "done" and st["confirmed"] == 1 and not st["confirm_failed"]
            assert st["groups"] == 1 and st["preview_revision"] == 1


if __name__ == "__main__":
    check()
