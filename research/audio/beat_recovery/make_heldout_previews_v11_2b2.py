"""Listening-only beat/downbeat markers for the frozen held-out pair."""
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
OUT = BASE/'heldout_pair_previews_v11_2b2'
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
        # A downbeat replaces its coincident beat tick, giving it a distinct sound.
        ordinary=[t for t in be if not any(abs(t-d)<.04 for d in db)]
        for times,kind in [(ordinary,'beat'),(db,'downbeat')]:
            for t in times:
                i=round((t-start)*sr)
                length=.105 if kind=='beat' else .17
                n=min(round(length*sr),len(x)-i)
                if n<=0:continue
                tt=np.arange(n)/sr
                # Briefly duck the song so the marker remains audible in loud sections.
                duck=np.minimum(1.,tt/.006)*np.minimum(1.,(length-tt)/.025)
                x[i:i+n]*=(1.-.78*duck)[:,None]
                attack=np.minimum(1.,tt/.002)
                if kind=='beat':
                    tone=.72*(.65*np.sin(2*np.pi*1900*tt)+.35*np.sin(2*np.pi*3000*tt))*np.exp(-tt*38)*attack
                else:
                    tone=.85*(.55*np.sin(2*np.pi*700*tt)+.45*np.sin(2*np.pi*2400*tt))*np.exp(-tt*20)*attack
                x[i:i+n]+=tone[:,None]
        gain=min(1.,.95/max(float(np.max(abs(x))),1e-9))
        x*=gain
        name=f'{track}--{label}.wav';path=OUT/name
        sf.write(path,x,sr,subtype='PCM_16')
        rows.append(dict(label=label,startSeconds=start,durationSeconds=len(x)/sr,beatMarkers=len(ordinary),downbeatMarkers=len(db),originalRms=original_rms,gainApplied=gain,file=name,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    all_rows.append(dict(track=track,recordingSha256=a['recordingSha256'],analysisSha256=hashlib.sha256(analysis_file.read_bytes()).hexdigest(),checkpointSha256=a['checkpointSha256'],previews=rows))
(OUT/'manifest.json').write_text(json.dumps(dict(schemaVersion='11.2B.2',markerDesign='Prominent high double-tone beat tick; lower bell-like downbeat; 78% short music duck at markers; downbeat replaces coincident beat tick; source timing preserved',tracks=all_rows),indent=2)+'\n')
html=['<!doctype html><meta charset="utf-8"><title>MixLab held-out beat check · louder markers</title><style>body{font:16px system-ui;background:#111;color:#eee;max-width:750px;margin:40px auto}audio{width:100%}</style><h1>Held-out pair · louder timing markers</h1><p>High tick: beat. Lower bell: downbeat. Music briefly dips under each marker. Original timing is preserved. Please check the irregular regions as well as the broad sections.</p>']
for group in all_rows:
    html.append(f'<h2>{group["track"].replace("_"," ").title()}</h2>')
    for row in group['previews']:
        html.append(f'<h3>{row["label"]} · {row["startSeconds"]:.1f}s</h3><audio controls src="{row["file"]}"></audio>')
(OUT/'index.html').write_text('\n'.join(html))
print([(g['track'],[(r['label'],r['beatMarkers'],r['downbeatMarkers']) for r in g['previews']]) for g in all_rows])
