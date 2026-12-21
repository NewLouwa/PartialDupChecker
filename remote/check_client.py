import pdc_remote as r,partialdup as p,ssl,http.client,json,os
from pathlib import Path
ep,ctx=r.settings()
def request(context,body):
 c=http.client.HTTPSConnection(ep.hostname,9443,context=context,timeout=10)
 try:
  c.request("POST","/v1/timeline",json.dumps(body),{"Content-Type":"application/json"})
  return c.getresponse().status
 finally:
  c.close()
try:
 request(ssl.create_default_context(cafile="/client/ca.crt"),{})
 raise AssertionError("certificate missing")
except (ssl.SSLError,ConnectionError,http.client.RemoteDisconnected):
 print("unauthenticated client rejected")
demo="/media/libx265-1920x1080.mp4"
bad=dict(protocol=r.PROTOCOL,name=Path(demo).name,identity=[1,"x"],duration=60,timeout=8,interval=2)
assert request(ctx,bad)==422
assert request(ctx,dict(bad,name="../app/worker.py"))==422
print("different copy + path escape rejected")
import tempfile
lab=tempfile.TemporaryDirectory()
os.environ["PDC_DB"]=os.path.join(lab.name,"integration.sqlite")
assert p.action_set_config(dict(config=dict(acceleration="remote")))["acceleration"]=="remote"
db=p._connect()
report=p._decode_progress(db,1,60)
assert report.acceleration=="remote"
a=p._ffmpeg_timeline(demo,2,"ffmpeg",90,report)
print("plugin",report.backend,len(a))
assert report.backend=="remote"
assert report.remote_access=="shared"
p.action_set_config(dict(config=dict(remote_access="transfer")))
report=p._decode_progress(db,1,60)
assert p._ffmpeg_timeline(demo,2,"ffmpeg",90,report)==a and report.backend=="remote"
p.action_set_config(dict(config=dict(remote_access="shared")))
report=p._decode_progress(db,1,60)
os.environ["PDC_REMOTE_URL"]="https://127.0.0.1:19443"
b=p._ffmpeg_timeline(demo,2,"ffmpeg",90,report)
assert a==b and report.backend=="cpu-fallback"
print("outage",report.backend,"hashes equal")
