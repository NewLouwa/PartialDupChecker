"""Run in the separate CPU client on the synthetic test corpus."""
import json, time, subprocess, pathlib
import partialdup as p
import tempfile
import os
lab=tempfile.TemporaryDirectory()
os.environ["PDC_DB"]=os.path.join(lab.name,"bench.sqlite")
db=p._connect()
if os.getenv("PDC_BENCH_THREADS")=="4":
    p._budget=lambda metrics:(4,1)
variant=os.getenv("PDC_BENCH_MODE","remote")
assert variant in ("remote","remote-hevc")
def once(path,mode):
    p.action_set_config(dict(config=dict(acceleration=mode)))
    report=p._decode_progress(db,1,duration)
    report.backend=None
    start=time.perf_counter()
    result=p._ffmpeg_timeline(str(path),2,"ffmpeg",180,report)
    expected="cpu" if mode=="cpu" or (mode=="remote-hevc" and "264" in path.name) else "remote"
    assert report.backend==expected,report.backend
    return time.perf_counter()-start,result
print("budget",p._resources(),p._budget(p._resources()),flush=True)
files=sorted(pathlib.Path('/media').glob('libx*.mp4'))
assert len(files)==4
for f in files:
    duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(f)]))
    samples={'cpu':[],variant:[]}
    reference=None
    for run in range(3):
        for mode in (['cpu',variant] if run%2==0 else [variant,'cpu']):
            dt,frames=once(f,mode)
            if reference is None:
                reference=frames
            assert reference==frames and len(frames)==int(duration/2),(f.name,mode,len(frames),sum(a!=b for a,b in zip(reference,frames)))
            samples[mode].append(round(dt,4))
    print(json.dumps(dict(name=f.name,duration=duration,count=len(reference),**samples)),flush=True)
