"""Experimental full-recording beat-window search; no reference cue inputs."""
import argparse
import json
from pathlib import Path
import numpy as np

def windows(track, bars):
    beats = np.asarray(track["beats"], dtype=float)
    rms = np.asarray(track["features"]["rms"], dtype=float)
    step = float(track["features"]["frameStepSeconds"])
    if not len(rms) or step <= 0 or not np.isfinite(beats).all() or not np.isfinite(rms).all() or np.any(np.diff(beats)<=0):
        raise ValueError("Invalid analysis")
    n = bars*4
    out = []
    for i in range(len(beats)-n):
        grid = beats[i:i+n+1]
        span = grid[-1]-grid[0]
        if grid[0]<0 or grid[-1]>track["duration"]: continue
        drift = float(np.max(np.abs(grid-grid[0]-np.arange(n+1)*span/n)))
        if drift > .12: continue
        energy = np.interp(np.linspace(grid[0],grid[-1],n,endpoint=False),np.arange(len(rms))*step,rms)
        if np.mean(energy)<.001: continue
        out.append((float(grid[0]),float(span),drift,energy))
    return out

def search(a,b,limit=12,bars_options=(4,8,16,32)):
    if a["audioId"]==b["audioId"]: raise ValueError("Distinct recordings required")
    candidates=[]
    for bars in bars_options:
        wa,wb=windows(a,bars),windows(b,bars)
        if not wa or not wb: continue
        starts=np.array([w[0] for w in wb])
        spans=np.array([w[1] for w in wb])
        drift=np.array([w[2] for w in wb])
        energy=np.stack([w[3] for w in wb])
        for start,span,error,ea in wa:
            ratio=span/spans
            valid=np.flatnonzero((ratio>=.92)&(ratio<=1.08))
            if not len(valid): continue
            # Relative energy similarity, not vocal or harmonic compatibility.
            level=np.abs(np.log((energy[valid].mean(axis=1)+.001)/(ea.mean()+.001)))
            cost=error+drift[valid]+np.abs(np.log(ratio[valid]))+.05*level
            for j in np.argsort(cost)[:limit]:
                k=valid[j]
                candidates.append(dict(startA=start,startB=float(starts[k]),duration=span,ratio=float(ratio[k]),bars=bars,cost=float(cost[j])))
    selected=[]
    for c in sorted(candidates,key=lambda c:c["cost"]):
        if any(c["bars"]==p["bars"] and abs(c["startA"]-p["startA"])<4 and abs(c["startB"]-p["startB"])<4 for p in selected): continue
        selected.append(c)
        if len(selected)>=limit: break
    return selected

def main():
    p=argparse.ArgumentParser()
    p.add_argument("a",type=Path);p.add_argument("b",type=Path)
    args=p.parse_args()
    a=json.loads(args.a.read_text());b=json.loads(args.b.read_text())
    print(json.dumps(dict(status="experimental",phraseVerified=False,vocalCollision="not_measured",listenerValidated=False,windowCounts={str(n): {"a":len(windows(a,n)), "b":len(windows(b,n))} for n in (4,8,16,32)}, candidatesByBars={str(n):search(a,b,limit=3,bars_options=(n,)) for n in (4,8,16,32)}, candidates=search(a,b)),indent=2,allow_nan=False))
if __name__=="__main__": main()
