"""Compare plan feasibility and timing on a frozen list of directed recording IDs.

This measures only source-grid predictions, not rendered alignment or quality.
No music is fetched or rendered.
"""
import argparse
import json
import math
from pathlib import Path

from audio_engine.advanced import nearest, file_hash
from backend import audio_api, advanced_audio
from fastapi import HTTPException


def timing(cue,a,b):
    if not cue:return None
    grids=[a["beats"],b["beats"]]
    starts=[cue["startA"],cue["startB"]]
    ends=[starts[0]+cue["duration"],starts[1]+cue["duration"]/cue["ratio"]]
    selected=[]
    for events,start,end in zip(grids,starts,ends):
        i,j=nearest(events,start),nearest(events,end)
        if i is None or j is None or j-i!=16 or abs(events[i]-start)>.07 or abs(events[j]-end)>.07:
            return {"status":"not_comparable_on_four_bar_grid"}
        selected.append([t-start for t in events[i:j+1]])
    drift=sorted(abs(x-y*cue["ratio"]) for x,y in zip(*selected))
    return {"status":"comparable","p95Ms":1000*drift[math.ceil(.95*len(drift))-1],
            "maxMs":1000*max(drift)}


def compare(pairs):
    results=[]
    for a,b in pairs:
        row={"a":a,"b":b}
        baseline=None
        try:baseline=audio_api.prepare_pair(a,b)[1]
        except HTTPException as exc:row["baselineUnavailable"]=str(exc.detail)
        try:
            _,left,_=advanced_audio.load(a);_,right,_=advanced_audio.load(b)
            _,candidate=advanced_audio.prepare(a,b)
            row.update(baseline=timing(baseline,left,right),challenger=timing(candidate,left,right),
                       candidatePlanId=candidate["planId"],baselinePlanId=baseline["planId"] if baseline else None)
        except HTTPException as exc:row["challengerUnavailable"]=str(exc.detail)
        results.append(row)
    return {"results":results,"scope":"source_grid_only","listenerValidated":False}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("manifest",type=Path,help="JSON array of ordered [audioId, audioId] pairs")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if not advanced_audio.enabled():parser.error("Set MIXLAB_ADVANCED_ENABLED=1 explicitly")
    pairs=json.loads(args.manifest.read_text())
    if not isinstance(pairs,list) or len(pairs)>1000 or any(not isinstance(p,list) or len(p)!=2 or
           not all(isinstance(x,str) and audio_api.ID_PATTERN.fullmatch(x) for x in p) for p in pairs):
        parser.error("Invalid pair manifest")
    result=compare(pairs);result["manifestSha256"]=file_hash(args.manifest)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False))
    print("Compared",len(pairs),"pairs; no listening-quality inference.")


if __name__=="__main__":
    main()
