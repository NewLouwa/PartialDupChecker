"""Remote pHash over mutual TLS. File transfers require an explicit choice."""
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import ssl
import time
from urllib.parse import urlsplit

PROTOCOL = "pdc-0.21-gray32-v1"
MAX_FRAMES = 150000
_backoff = 0


def hevc(path, probe):
    """Probe only the first video stream. Unknown codecs stay on the CPU."""
    import subprocess
    if not probe:
        return False
    try:
        proc=subprocess.run([probe,"-v","error","-protocol_whitelist","file",
            "-select_streams","v:0","-show_entries","stream=codec_name",
            "-of","default=nw=1:nk=1",str(path)],capture_output=True,timeout=5,check=True)
        return proc.stdout.strip()==b"hevc"
    except (OSError,subprocess.SubprocessError):
        return False


def identity(path):
    # Detect a mapping mistake or stale copy without streaming the entire film.
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = hashlib.sha256()
        for pos in (0, max(0, size//2-32768), max(0, size-65536)):
            stream.seek(pos)
            digest.update(stream.read(65536))
    return [size, digest.hexdigest()]


def relative(path, root):
    root = Path(root).resolve(strict=True)
    file = Path(path).resolve(strict=True)
    name = file.relative_to(root).as_posix()
    if not file.is_file() or "\\" in name:
        raise ValueError("Invalid media")
    return file, name


def mapped(root, name):
    if not isinstance(name,str) or not name or "\\" in name or any(
            x in ("", ".", "..") for x in name.split("/")):
        raise ValueError("Invalid relative path")
    path, canonical = relative(Path(root)/name, root)
    if canonical != name:
        raise ValueError("Aliases not allowed")
    return path


def connection_options():
    if any(key in os.environ for key in ("PDC_REMOTE_URL","PDC_REMOTE_TLS","PDC_REMOTE_ROOT")):
        return os.environ["PDC_REMOTE_URL"], Path(os.environ["PDC_REMOTE_TLS"]), os.environ["PDC_REMOTE_ROOT"]
    directory = Path.home()/".stash"/"plugin-data"/"partial_dup_checker"/"remote"
    cfg = json.loads((directory/"client.json").read_text(encoding="utf-8"))
    if not isinstance(cfg,dict) or not all(isinstance(cfg.get(k),str) and cfg[k] for k in ("url","root")):
        raise ValueError("Invalid worker configuration")
    if not Path(cfg["root"]).is_absolute():
        raise ValueError("Expected an absolute media root")
    return cfg["url"], directory, cfg["root"]


def settings(options=None):
    url,tls,_ = options or connection_options()
    endpoint = urlsplit(url)
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.path not in ("","/") or endpoint.query or endpoint.fragment):
        raise ValueError("Expected HTTPS origin")
    ctx = ssl.create_default_context(cafile=str(tls/"ca.crt"))
    ctx.load_cert_chain(str(tls/"client.crt"), str(tls/"client.key"))
    return endpoint, ctx


def validate(reply, payload):
    if not isinstance(reply,dict) or reply.get("protocol") != PROTOCOL or reply.get("backend")!="cuda":
        raise ValueError("Incompatible decoder")
    if reply.get("identity") != payload["identity"]:
        raise ValueError("Media changed")
    hashes = reply.get("hashes")
    if not isinstance(hashes,list) or not 0 < len(hashes) <= MAX_FRAMES:
        raise ValueError("Invalid sample count")
    if any(type(n) is not int or not 0 <= n < 2**64 for n in hashes):
        raise ValueError("Invalid fingerprint")
    return [(i*payload["interval"], h) for i,h in enumerate(hashes)]


def fetch(path, interval, duration, timeout, access="shared"):
    deadline = time.monotonic() + timeout
    options = connection_options()
    endpoint,ctx = settings(options)
    file,name = relative(path, options[2])
    payload = dict(protocol=PROTOCOL, name=name, identity=identity(file),
                   interval=interval, duration=duration, timeout=timeout)
    session = http.client.HTTPSConnection(endpoint.hostname, endpoint.port or 9443,
                                          timeout=min(4,timeout), context=ctx)
    try:
        session.connect()
        session.sock.settimeout(timeout)
        upload = access == "transfer"
        if upload:
            payload["name"] = "clip" + file.suffix.lower()
        session.request("POST","/v1/prepare" if upload else "/v1/timeline",json.dumps(payload,allow_nan=False),
                        {"Content-Type":"application/json"})
        response = session.getresponse()
        if upload:
            if response.status != 200 or json.loads(response.read(256)) != {"ready": PROTOCOL} or session.sock is None:
                raise OSError("Transfer unavailable")
            size = payload["identity"][0]
            with file.open("rb") as src:
                session.putrequest("POST","/v1/upload")
                session.putheader("Content-Type","application/octet-stream")
                session.putheader("Content-Length",str(size))
                session.endheaders()
                left = size
                while left:
                    chunk = src.read(min(left, 262144))
                    if not chunk:
                        raise OSError("Short input")
                    session.sock.settimeout(max(0.01, deadline-time.monotonic()))
                    if time.monotonic() >= deadline:
                        raise TimeoutError()
                    session.send(chunk)
                    left -= len(chunk)
            session.sock.settimeout(max(0.01, deadline-time.monotonic()))
            response = session.getresponse()
        if response.status != 200:
            raise OSError("Decoder unavailable")
        result = validate(json.loads(response.read(4_000_001)),payload)
        if identity(file)!=payload["identity"]:
            raise ValueError("Local copy changed")
        return result
    finally:
        session.close()


def attempt(path, interval, duration, timeout, report):
    global _backoff
    if time.monotonic() < _backoff:
        return None
    if not duration or not math.isfinite(duration) or duration/interval>MAX_FRAMES:
        return None
    try:
        report.backend="remote"
        report.threads=0
        report(0)
        return fetch(path,interval,duration,min(timeout*0.75,900),getattr(report,"remote_access","shared"))
    except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException,OverflowError):
        _backoff=time.monotonic()+30
        return None
    finally:
        report(None)
