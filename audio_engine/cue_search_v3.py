"""Experimental source-grid ranking; not a production recommendation."""
import argparse
import json
import numpy as np
from pathlib import Path

def windows(grid, bars):
    beats = np.asarray(grid["beats"], dtype=float)
    downs = np.asarray(grid["downbeats"], dtype=float)
    if not all(np.all(np.isfinite(x)) and np.all(np.diff(x)>0) for x in (beats, downs)):
        raise ValueError("Invalid grid")
    indices = np.array([np.argmin(abs(beats-d)) for d in downs])
    for i in range(len(downs)-bars):
        ids = indices[i:i+bars+1]
        if not np.all(np.diff(ids)==4) or np.max(abs(beats[ids]-downs[i:i+bars+1]))>.07:
            continue
        t = beats[ids[0]:ids[-1]+1]
        span = t[-1]-t[0]
        if span <= 0:
            continue
        yield float(t[0]), float(span), t-t[0]

def rank(a,b,va,vb):
    if not all(v["passed"] and v["snrDb"]>=20 and v["correlation"]>=.99 and v["lengthDifferenceMs"]<=10 for v in (va,vb)):
        raise ValueError("Vocal evidence failed")
    ea,eb = [np.asarray(v["vocalRelative"],float) for v in (va,vb)]
    if not all(np.all(np.isfinite(e)) and np.all(e>=0) for e in (ea,eb)):
        raise ValueError("Invalid envelope")
    result = {}
    for bars in (4,8,16,32):
        rows=[]
        wb=list(windows(b,bars))
        for sa,da,ta in windows(a,bars):
            for sb,db,tb in wb:
                ratio=da/db
                if not .92<=ratio<=1.08:
                    continue
                drift=abs(ta-tb*ratio)
                p95=float(np.percentile(drift,95))
                if p95>.035 or max(drift)>.07:
                    continue
                t=np.arange(.05,da,.1)
                ia=((sa+t)/va["step"]).astype(int)
                ib=((sb+t/ratio)/vb["step"]).astype(int)
                if max(ia)>=len(ea) or max(ib)>=len(eb):
                    continue
                collision=float(np.mean((ea[ia]>=.1)&(eb[ib]>=.1)))
                cost=.5*p95/.035+.2*abs(np.log(ratio))/.084+.3*collision
                rows.append(dict(startA=sa,startB=sb,duration=da,ratio=ratio,bars=bars,beatDriftP95Ms=p95*1000,vocalActivityOverlap=collision,cost=float(cost)))
        selected=[]
        for row in sorted(rows,key=lambda r:r["cost"]):
            if any(abs(row["startA"]-r["startA"])<4 and abs(row["startB"]-r["startB"])<4 for r in selected):
                continue
            selected.append(row)
            if len(selected)==3:
                break
        result[str(bars)]={"eligible":len(rows),"top":selected}
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("grids")
    p.add_argument("vocals")
    p.add_argument("a")
    p.add_argument("b")
    args=p.parse_args()
    g={r["audioId"]:r for r in json.loads(Path(args.grids).read_text())}
    v={r["audioId"]:r for r in json.loads(Path(args.vocals).read_text())}
    if args.a==args.b:
        raise ValueError("Distinct recordings required")
    print(json.dumps(dict(candidatesByBars=rank(g[args.a],g[args.b],v[args.a],v[args.b]),phraseVerified=False,listenerValidated=False,productionPromotion=False),indent=2,allow_nan=False))

if __name__=="__main__":
    main()
