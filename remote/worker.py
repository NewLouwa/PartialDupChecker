"""One NVDEC request at a time. Never receives a Stash API key."""
import json
import math
import os
from pathlib import Path
import ssl
import subprocess
import threading
import tempfile
import time
import shutil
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


def parameters(req):
    if req["protocol"]!=PROTOCOL:
        raise ValueError()
    if Path(req["name"]).suffix.lower() not in {".mp4",".mkv",".webm",".mov",".avi",".m4v",".ts",".m2ts",".mpg",".mpeg",".wmv",".flv"}:
        raise ValueError()
    interval,duration,timeout=map(float,(req["interval"],req["duration"],req["timeout"]))
    if not (.2<=interval<=30 and 0<duration<=86400 and 0<timeout<=900 and duration/interval<=MAX_FRAMES):
        raise ValueError()
    return interval,duration,timeout


def timeline(req, path=None):
    interval,duration,timeout=parameters(req)
    if path is None:
        path=mapped(root,req["name"])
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


def capacity(req):
    parameters(req)
    size=req["identity"][0]
    limit=int(os.getenv("PDC_TRANSFER_MIB","1024"))*1024**2
    if type(size) is not int or not 0<size<=limit or size+16*1024**2>shutil.disk_usage("/tmp").free:
        raise ValueError()
    return size


def receive(req, stream, sock, deadline):
    left=capacity(req)
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="pdc-") as directory:
        path=Path(directory)/("clip"+Path(req["name"]).suffix.lower())
        with path.open("xb") as out:
            while left:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise TimeoutError()
                sock.settimeout(min(8,remaining))
                chunk=stream.read1(min(left,262144))
                if not chunk:
                    raise ValueError()
                out.write(chunk)
                left-=len(chunk)
        sock.settimeout(8)
        return timeline(dict(req,timeout=deadline-time.monotonic()),path)


class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    pending=None

    def finish(self):
        if self.pending is not None:
            slot.release()
            self.pending=None
        super().finish()

    def log_message(self,*args):
        pass

    def reply(self,status,data):
        body=json.dumps(data,separators=(",",":")).encode()
        self.send_response(status)
        if self.close_connection:
            self.send_header("Connection","close")
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.close_connection=True
        if self.pending is None and not slot.acquire(False):
            return self.reply(429,{})
        pending,self.pending=self.pending,None
        try:
            if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1:
                return self.reply(400,{})
            n=int(self.headers.get("Content-Length","0"))
            if pending is not None:
                req,deadline=pending
                if self.path!="/v1/upload" or self.headers.get("Content-Type")!="application/octet-stream" or n!=capacity(req):
                    return self.reply(400,{})
                data=receive(req,self.rfile,self.connection,deadline)
            else:
                if self.path not in ("/v1/timeline","/v1/prepare") or self.headers.get("Content-Type")!="application/json":
                    return self.reply(404,{})
                if not 0<n<=16384:
                    return self.reply(413,{})
                req=json.loads(self.rfile.read(n))
                if self.path=="/v1/prepare":
                    capacity(req)
                    if not available():
                        raise BlockingIOError()
                    self.pending=req,time.monotonic()+float(req["timeout"])
                    self.close_connection=False
                    return self.reply(200,{"ready":PROTOCOL})
                data=timeline(req)
        except BlockingIOError:
            return self.reply(429,{})
        except (ValueError,TypeError,KeyError,OverflowError):
            return self.reply(422,{})
        except Exception as exc:
            print("decode unavailable",type(exc).__name__,flush=True)
            return self.reply(503,{})
        finally:
            if self.pending is None:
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
