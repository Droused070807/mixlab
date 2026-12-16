"""Research-only adaptation of phrase_intelligence.py to the two fingerprinted grids."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, stft

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
OUT = {}
settings = [("where_you_are", "where_you_are_v11_1b2.json"), ("beauty_and_a_beat", "beauty_and_a_beat_v11_2a.json")]
output_name = 'musical_structure_v11_2a.json'
if len(sys.argv) == 4:
    settings = [("club_cant_handle_me", sys.argv[1]), ("on_the_floor", sys.argv[2])]
    output_name = sys.argv[3]
for key, name in settings:
    a = json.loads((BASE / name).read_text())
    source = ROOT / a["recording"]
    sr = 11025
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(source), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"])
    y = np.frombuffer(raw, np.float32)
    f, t, z = stft(y, fs=sr, nperseg=2048, noverlap=1536, boundary=None)
    power = abs(z) ** 2
    rms = np.sqrt(np.mean(power, axis=0))
    flux = np.r_[0, np.mean(np.maximum(0, np.diff(abs(z), axis=1)), axis=0)]
    centroid = (power * f[:, None]).sum(axis=0) / np.maximum(power.sum(axis=0), 1e-12)
    bands = []
    total = np.maximum(power.sum(axis=0), 1e-12)
    for lo, hi in [(20,250),(250,500),(500,2000),(2000,5000),(5000,sr/2)]:
        bands.append(power[(f>=lo)&(f<hi)].sum(axis=0)/total)
    mat = np.column_stack([20*np.log10(rms+1e-8), np.log1p(flux), np.log1p(centroid), *bands])
    beats = np.asarray(a["beats"]); down = np.asarray(a["downbeats"])
    nearest = np.clip(np.searchsorted(beats, down), 0, len(beats)-1)
    counts = np.diff(nearest)
    bars = []
    for i, (start, end, count) in enumerate(zip(down[:-1], down[1:], counts)):
        mask = (t >= start) & (t < end)
        if mask.sum() < 3: continue
        bars.append(dict(index=i, start=float(start), end=float(end), beatCount=int(count), features=mat[mask].mean(axis=0).tolist()))
    feature = np.asarray([b["features"] for b in bars])
    med = np.median(feature, axis=0)
    scale = np.percentile(feature,75,axis=0)-np.percentile(feature,25,axis=0)
    smooth = gaussian_filter1d(np.clip((feature-med)/np.maximum(scale,.05),-5,5),sigma=.75,axis=0)
    novelty = np.zeros(len(bars))
    for i in range(4,len(bars)-4): novelty[i] = np.sqrt(np.mean((smooth[i:i+4].mean(axis=0)-smooth[i-4:i].mean(axis=0))**2))
    threshold=max(.35,float(np.percentile(novelty,75)))
    peaks,_=find_peaks(novelty,height=threshold,prominence=.15,distance=4)
    boundaries=[]
    for i in peaks:
        before=feature[i-4:i].mean(axis=0); after=feature[i:i+4].mean(axis=0)
        region=bars[i-4:i+4]
        valid=all(b["beatCount"]==4 for b in region) and all(b["index"]==prev["index"]+1 for prev,b in zip(region,region[1:]))
        ed=float(after[0]-before[0]); bd=float(after[3]-before[3]); od=float(after[1]-before[1])
        label="ENERGY_RISE" if ed>=3 and bd>=.02 else "ENERGY_FALL" if ed<=-3 else "TEXTURE_CHANGE"
        boundaries.append(dict(seconds=bars[i]["start"],barIndex=bars[i]["index"],novelty=float(novelty[i]),energyChangeDb=ed,bassRatioChange=bd,onsetChange=od,type=label,localFourBeatGrid=valid,status="UNVERIFIED_BOUNDARY"))
    irregular=[dict(index=b["index"],start=b["start"],end=b["end"],beatCount=b["beatCount"]) for b in bars if b["beatCount"]!=4]
    OUT[key]=dict(recordingSha256=a["recordingSha256"],checkpointSha256=a["checkpointSha256"],method="adaptation of audio_engine/phrase_intelligence.py: four-bar feature novelty, 75th percentile/.35 height, .15 prominence, four-bar peak separation",featureMethod="ffmpeg mono 11025 Hz; scipy STFT 2048-point, 512-hop; RMS, positive spectral flux, centroid, five band ratios",durationSeconds=len(y)/sr,beats=a["beats"],downbeats=a["downbeats"],bars=bars,boundaries=boundaries,irregularBars=irregular,vocalActivity="UNKNOWN; no validated detector or stem annotation for these exact recordings",cueDetr="No fingerprint-matched CUE-DETR output found; existing research model was not rerun",status="RESEARCH_ONLY")
(BASE/output_name).write_text(json.dumps(dict(schemaVersion='11.2A' if len(sys.argv)==1 else '11.2B',tracks=OUT),indent=2)+'\n')
for key,d in OUT.items(): print(key,'duration',round(d['durationSeconds'],2),'boundaries',[(round(x['seconds'],2),x['type'],x['localFourBeatGrid']) for x in d['boundaries']],'irregular',d['irregularBars'])
