"""Listening-only beat/downbeat markers for the frozen held-out pair."""
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
OUT = BASE/'heldout_pair_previews_v11_2b'
OUT.mkdir(exist_ok=True)
settings = [
    ('club_cant_handle_me', 'club_cant_handle_me_v11_2b.json', [('intro',0),('first-section',32),('middle',110),('later',180),('irregular-end',218)]),
    ('on_the_floor', 'on_the_floor_v11_2b.json', [('intro',0),('irregular-intro',15),('first-section',45),('middle',125),('later',210)]),
]
all_rows=[]
sr=44100
for track,file,windows in settings:
    analysis_file=BASE/file
    a=json.loads(analysis_file.read_text())
    source=ROOT/a['recording']
    beats=np.asarray(a['beats']); down=np.asarray(a['downbeats'])
    rows=[]
    for label,start in windows:
        raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-ss',str(start),'-i',str(source),'-t','15','-f','f32le','-ac','2','-ar',str(sr),'-'])
        x=np.frombuffer(raw,np.float32).reshape(-1,2).copy()
        original_rms=float(np.sqrt(np.mean(x**2)))
        be=[float(t) for t in beats if start<=t<start+len(x)/sr]
        db=[float(t) for t in down if start<=t<start+len(x)/sr]
        for times,hz,amp,length,decay in [(be,880,.10,.045,65),(db,1320,.18,.115,32)]:
            for t in times:
                i=round((t-start)*sr);n=min(round(length*sr),len(x)-i)
                if n>0:
                    tt=np.arange(n)/sr
                    x[i:i+n]+=(amp*np.sin(2*np.pi*hz*tt)*np.exp(-tt*decay))[:,None]
        gain=min(1.,.95/max(float(np.max(abs(x))),1e-9))
        x*=gain
        name=f'{track}--{label}.wav';path=OUT/name
        sf.write(path,x,sr,subtype='PCM_16')
        rows.append(dict(label=label,startSeconds=start,durationSeconds=len(x)/sr,beatMarkers=len(be),downbeatMarkers=len(db),originalRms=original_rms,gainApplied=gain,file=name,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    all_rows.append(dict(track=track,recordingSha256=a['recordingSha256'],analysisSha256=hashlib.sha256(analysis_file.read_bytes()).hexdigest(),checkpointSha256=a['checkpointSha256'],previews=rows))
(OUT/'manifest.json').write_text(json.dumps(dict(schemaVersion='11.2B',markerDesign='880 Hz beat tick; louder 1320 Hz downbeat chime; source timing preserved',tracks=all_rows),indent=2)+'\n')
html=['<!doctype html><meta charset="utf-8"><title>MixLab held-out beat check</title><style>body{font:16px system-ui;background:#111;color:#eee;max-width:750px;margin:40px auto}audio{width:100%}</style><h1>Held-out pair · beat and downbeat check</h1><p>Short tick: beat. Higher, louder chime: downbeat. Original timing is preserved. Please check the irregular regions as well as the broad sections.</p>']
for group in all_rows:
    html.append(f'<h2>{group["track"].replace("_"," ").title()}</h2>')
    for row in group['previews']:
        html.append(f'<h3>{row["label"]} · {row["startSeconds"]:.1f}s</h3><audio controls src="{row["file"]}"></audio>')
(OUT/'index.html').write_text('\n'.join(html))
print([(g['track'],[(r['label'],r['beatMarkers'],r['downbeatMarkers']) for r in g['previews']]) for g in all_rows])
