"""Generate four synthetic fixtures in a new directory for the worker and test client."""
import subprocess
import sys
from pathlib import Path

output=Path(sys.argv[1])
output.mkdir(exist_ok=False)
for codec,size,seconds in [('libx264','1280x720',60),('libx264','1920x1080',60),
                           ('libx265','1920x1080',60),('libx265','3840x2160',24)]:
    options=['-x265-params','pools=2:frame-threads=2:log-level=error'] if codec=='libx265' else []
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size='+size+':rate=30',
                    '-t',str(seconds),'-c:v',codec,'-preset','ultrafast','-threads','2',
                    '-pix_fmt','yuv420p',*options,'-movflags','+faststart','-n',
                    str(output/(codec+'-'+size+'.mp4'))],check=True)
