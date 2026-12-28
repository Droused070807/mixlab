"""Experimental transition policy, independent of model runtimes and legacy rankers."""
import bisect
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean

from audio_engine.library import analysis_root

VERSION = "1.0"
MAX_WINDOWS = 48


def advanced_root():
    return Path(os.getenv("MIXLAB_ADVANCED_ANALYSIS", analysis_root().parent / "advanced")).expanduser().resolve()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def number(v):
    return isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v)


def grid(values, duration):
    if not isinstance(values,list) or len(values)>50000 or any(not number(x) or not 0<=x<=duration+.05 for x in values):
        raise ValueError("Invalid beat grid.")
    if any(y<=x for x,y in zip(values,values[1:])):
        raise ValueError("Nonmonotonic beat grid.")
    return values


def validate(record, audio_id, duration, analysis_hash):
    if (record.get("version")!=VERSION or record.get("audioId")!=audio_id or
            record.get("analysisHash")!=analysis_hash):
        raise ValueError("Advanced analysis does not match the current recording analysis.")
    if not number(record.get("duration")) or abs(record["duration"]-duration)>.05:
        raise ValueError("Advanced duration does not match.")
    provider=record.get("provider")
    if not isinstance(provider,dict) or not provider.get("model") or not provider.get("revision"):
        raise ValueError("Missing grid provenance.")
    grid(record.get("beats"),duration)
    grid(record.get("downbeats"),duration)
    for key in ("boundaries","cues"):
        rows=record.get(key,[])
        if not isinstance(rows,list) or len(rows)>5000 or any(
            not isinstance(r,dict) or not number(r.get("seconds")) or not 0<=r["seconds"]<=duration
            or not number(r.get("score")) or not 0<=r["score"]<=1 for r in rows):
            raise ValueError("Invalid boundary or cue metadata.")
    for row in record.get("cues",[]):
        if not row.get("model") or not row.get("revision"):
            raise ValueError("Missing cue provenance.")
    stems=record.get("stems")
    if stems is not None:
        if (not isinstance(stems,dict) or not isinstance(stems.get("provider"),dict)
                or not stems["provider"].get("model") or not stems["provider"].get("revision")
                or not number(stems.get("snrDb")) or stems["snrDb"]<20
                or not number(stems.get("correlation")) or not .99<=stems["correlation"]<=1.00001
                or not number(stems.get("step")) or stems["step"]!=.1):
            raise ValueError("Unvalidated stem reconstruction.")
        values=stems.get("vocalRelative")
        if (not isinstance(values,list) or len(values)>1000000 or len(values)*.1<duration-.15
                or any(not number(v) or v<0 for v in values)):
            raise ValueError("Invalid vocal envelope.")
    return record


def nearest(values,target):
    i=bisect.bisect_left(values,target)
    candidates=[j for j in (i-1,i) if 0<=j<len(values)]
    return min(candidates,key=lambda j:abs(values[j]-target)) if candidates else None


def proximity(rows, seconds):
    # Scores are model outputs / heuristics, not calibrated probabilities.
    return max((r["score"]*math.exp(-.5*((r["seconds"]-seconds)/1.5)**2)
                for r in rows if abs(r["seconds"]-seconds)<=4),default=0.)


def windows(track, outgoing):
    beats,down=track["beats"],track["downbeats"]
    if len(beats)<17:return []
    aligned=[nearest(beats,t) for t in down]
    choices=[]
    for i in range(len(down)-4):
        indices=aligned[i:i+5]
        if any(j is None for j in indices):continue
        if any(abs(beats[j]-t)>.07 for j,t in zip(indices,down[i:i+5])):continue
        if any(y-x!=4 for x,y in zip(indices,indices[1:])):continue
        start,end=beats[indices[0]],beats[indices[-1]]
        span=end-start
        if not 3<=span<=24 or end>track["duration"]:continue
        # Preserve enough solo music; prefer later exits and earlier entrances.
        if outgoing and start<track["duration"]*.35:continue
        if not outgoing and start>track["duration"]*.55:continue
        offsets=[t-start for t in beats[indices[0]:indices[-1]+1]]
        drift=max(abs(t-j*span/16) for j,t in enumerate(offsets))
        if drift>.12:continue
        boundary=max(proximity(track.get("boundaries",[]),start),proximity(track.get("boundaries",[]),end))
        cue=proximity(track.get("cues",[]),start)
        position=start/track["duration"] if outgoing else 1-start/track["duration"]
        choices.append({"start":start,"span":span,"offsets":offsets,"boundary":boundary,
                        "cue":cue,"position":position,"drift":drift})
    return sorted(choices,key=lambda w:(-(.45*w["boundary"]+.35*w["cue"]+.20*w["position"]),w["start"]))[:MAX_WINDOWS]


def vocal_collision(a,b,wa,wb):
    if not a.get("stems") or not b.get("stems"):return None
    # Relative vocal RMS > -20 dB in both source windows. Explicit proxy, not lyric detection.
    envelopes=[a["stems"]["vocalRelative"],b["stems"]["vocalRelative"]]
    count=max(1,int(wa["span"]/.1))
    collision=0
    for i in range(count):
        fraction=(i+.5)/count
        indices=[int((w["start"]+fraction*w["span"])/.1) for w in (wa,wb)]
        if any(j>=len(e) for j,e in zip(indices,envelopes)):return None
        collision+=all(e[j]>=.1 for j,e in zip(indices,envelopes))
    return collision/count


def candidates(a,b):
    if a["audioId"]==b["audioId"]:return []
    results=[]
    for wa in windows(a,True):
        for wb in windows(b,False):
            ratio=wa["span"]/wb["span"]
            if not .92<=ratio<=1.08:continue
            drift=sorted(abs(x-y*ratio) for x,y in zip(wa["offsets"],wb["offsets"]))
            p95=drift[math.ceil(.95*len(drift))-1]
            if p95>.035 or max(drift)>.07:continue
            risk=vocal_collision(a,b,wa,wb)
            components={"timing":math.exp(-.5*(p95/.035)**2),
                        "stretch":math.exp(-.5*((ratio-1)/.04)**2),
                        "structure":mean([wa["boundary"],wb["boundary"]]),
                        "cue":mean([wa["cue"],wb["cue"]]),
                        "position":mean([wa["position"],wb["position"]])}
            weights={"timing":.40,"stretch":.20,"structure":.15,"cue":.10,"position":.15}
            if risk is not None:
                weights={k:v*.8 for k,v in weights.items()}
                weights["vocals"]=.20;components["vocals"]=1-risk
            score=sum(weights[k]*v for k,v in components.items())
            # Existing stereo recipes only. Do not claim stem isolation or vocal removal.
            technique="CUT" if risk is not None and risk>.25 else "SMOOTH"
            results.append({"startA":wa["start"],"startB":wb["start"],"duration":wa["span"],
                            "ratio":ratio,"suggested":technique,"approved":False,
                            "beatDriftP95Ms":round(p95*1000,3),"beatDriftMaxMs":round(max(drift)*1000,3),
                            "vocalCollisionPct":None if risk is None else round(risk*100,2),
                            "score":round(score*100,4),"scoreComponents":components,
                            "basis":"model_downbeats_and_structure" if risk is None else "model_downbeats_structure_stem_envelopes",
                            "status":"experimental"})
    return sorted(results,key=lambda r:(-r["score"],r["startA"],r["startB"]))
