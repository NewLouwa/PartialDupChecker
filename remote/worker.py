"""One NVDEC request at a time. Never receives a Stash API key."""
import json
import math
import os
from pathlib import Path
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

import partialdup as p
from pdc_remote import identity,mapped,MAX_FRAMES,PROTOCOL

slot=threading.BoundedSemaphore(1)
root=Path("/media")


def available():
    stats=subprocess.check_output(["nvidia-smi","-i","0",
        "--query-gpu=utilization.gpu,utilization.decoder,memory.free",
        "--format=csv,noheader,nounits"],timeout=3,text=True)
    gpu,decode,free=map(int,stats.strip().split(","))
    return gpu<65 and decode<50 and free>=1024


def timeline(req):
    if req["protocol"]!=PROTOCOL:
        raise ValueError()
    path=mapped(root,req["name"])
    if path.suffix.lower() not in {".mp4",".mkv",".webm",".mov",".avi",".m4v",".ts",".m2ts",".mpg",".mpeg",".wmv",".flv"}:
        raise ValueError()
    interval,duration,timeout=map(float,(req["interval"],req["duration"],req["timeout"]))
    if not (.2<=interval<=30 and 0<duration<=86400 and 0<timeout<=900 and duration/interval<=MAX_FRAMES):
        raise ValueError()
    if identity(path)!=req["identity"]:
        raise ValueError()
    if not available():
        raise BlockingIOError()
    def report(position):
        pass
    report.duration=duration
    report.acceleration="remote-service"
    frames=p._ffmpeg_timeline(str(path),interval,"/usr/bin/ffmpeg",timeout,report)
    if report.backend!="cuda" or not frames or len(frames)>MAX_FRAMES or identity(path)!=req["identity"]:
        raise ValueError()
    return dict(protocol=PROTOCOL,backend="cuda",identity=req["identity"],
                hashes=[int(h) for t,h in frames])


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,data):
        body=json.dumps(data,separators=(",",":")).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path!="/v1/timeline" or self.headers.get("Content-Type")!="application/json":
            return self.reply(404,{})
        if not slot.acquire(False):
            return self.reply(429,{})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=16384:
                return self.reply(413,{})
            data=timeline(json.loads(self.rfile.read(n)))
        except BlockingIOError:
            return self.reply(429,{})
        except (ValueError,TypeError,KeyError,OverflowError):
            return self.reply(422,{})
        except Exception as exc:
            print("decode unavailable",type(exc).__name__,flush=True)
            return self.reply(503,{})
        finally:
            slot.release()
        self.reply(200,data)


class Server(ThreadingHTTPServer):
    def get_request(self):
        sock,peer=super().get_request()
        sock.settimeout(8)
        return self.ctx.wrap_socket(sock,server_side=True),peer


if __name__=="__main__":
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.load_verify_locations("/tls/ca.crt")
    ctx.load_cert_chain("/tls/server.crt","/tls/server.key")
    with Server(("0.0.0.0",9443),Handler) as service:
        service.ctx=ctx
        service.serve_forever()
