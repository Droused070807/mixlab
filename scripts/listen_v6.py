"""Render a private, randomized V3-versus-V6 listening session locally.

Select the top candidate from each ranking on the same eligible set, at
8/16/32 bars. Use identical late-exit automation and RMS matching within
each pair. Only read hash-verified recordings inside the authorized root.
"""
import argparse
import hashlib
import json
import math
import random
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 44100
TAIL = 5.
LENGTHS = (8, 16, 32)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def recording(root, analysis_dir, aid):
    if not re.fullmatch("[0-9a-f]{64}", aid):
        raise ValueError("Invalid recording ID")
    root = Path(root).resolve()
    data = json.loads((Path(analysis_dir)/(aid+".json")).read_text())
    if data["audioId"] != aid:
        raise ValueError("Analysis ID mismatch")
    path = (root/data["filename"]).resolve()
    if not path.is_relative_to(root) or not path.is_file() or sha256(path) != aid:
        raise ValueError("Authorized recording missing or changed")
    duration = float(data["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid recording duration")
    return path, duration


def decode(path, start, duration):
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", str(start),
        "-i", str(path), "-t", str(duration), "-f", "f32le",
        "-ar", str(SR), "-ac", "2", "-"
    ], timeout=180)
    return np.frombuffer(raw, dtype="<f4").reshape(-1, 2)


def validate_cue(row, bars, duration_a, duration_b):
    sa, sb, d, ratio = (float(row[k]) for k in ("startA", "startB", "duration", "ratio"))
    if (not np.isfinite([sa,sb,d,ratio]).all() or row["bars"] != bars
            or min(sa,sb) < 0 or not .5 <= d <= 180 or not .92 <= ratio <= 1.08
            or sa+d > duration_a or sb+(d+TAIL)/ratio > duration_b):
        raise ValueError("Cue outside source recording or supported bounds")
    return sa, sb, d, ratio


def require_length(signal, n):
    if signal.ndim != 2 or signal.shape[1] != 2 or not np.isfinite(signal).all():
        raise ValueError("Invalid decoded signal")
    if len(signal) < n:
        raise ValueError("Short decoded/stretched signal; refusing to pad audio")
    return signal[:n]


def mix_signal(a, b, overlap):
    """Exactly the same late exit for both arms; no EQ or stem modifications."""
    if overlap < 2 or len(a) != overlap or len(b) <= overlap:
        raise ValueError("Invalid overlap")
    t = np.linspace(0., 1., overlap, dtype=np.float32)
    ga = np.clip((1-t)/.125, 0, 1)
    gb = np.clip(np.arange(overlap, dtype=np.float32)/(SR*.03), 0, 1)
    result = b.copy()
    result[:overlap] = a*ga[:,None] + b[:overlap]*gb[:,None]
    # Short playback edge ramps; no changes to the transition itself.
    edge = min(round(.01*SR), overlap//2)
    if edge > 1:
        ramp = np.linspace(0, 1, edge, dtype=np.float32)
        result[:edge] *= ramp[:,None]
        result[-edge:] *= ramp[::-1,None]
    return result


def render(path_a, path_b, cue, bars, duration_a, duration_b, stretch, decoder=decode):
    sa,sb,d,ratio = validate_cue(cue,bars,duration_a,duration_b)
    n = round(d*SR)
    total = n+round(TAIL*SR)
    # Decode a few additional samples to accommodate resampling rounding;
    # never synthesize missing source content.
    a = require_length(decoder(path_a,sa,min(d+.02,duration_a-sa)),n)
    source = decoder(path_b,sb,min((d+TAIL)/ratio+.02,duration_b-sb))
    b = require_length(stretch(source,ratio),total)
    return mix_signal(a,b,n)


def normalize_pair(signals, target_db=-18.):
    """Match full-clip unweighted RMS, then apply a common peak ceiling."""
    levels = [float(np.sqrt(np.mean(x*x,dtype=np.float64))) for x in signals]
    if any(not math.isfinite(x) or x < 1e-6 for x in levels):
        raise ValueError("Silent or invalid render")
    target = 10**(target_db/20)
    gains = [target/x for x in levels]
    ceiling = min(1., .96/max(float(np.max(np.abs(x)))*g for x,g in zip(signals,gains)))
    return [x*(g*ceiling) for x,g in zip(signals,gains)], [g*ceiling for g in gains]


def write_wav(path, signal):
    if not np.isfinite(signal).all() or float(np.max(np.abs(signal))) > .96001:
        raise ValueError("Unsafe render peak")
    pcm = np.rint(signal*32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return dict(seconds=len(signal)/SR,
                rmsDbFS=20*math.log10(float(np.sqrt(np.mean(signal*signal,dtype=np.float64)))),
                samplePeak=float(np.max(np.abs(signal))), fullScaleSamples=int(np.sum(abs(pcm)>=32767)))


def choose(result, seed):
    rng = random.Random(seed)
    bars_order = list(LENGTHS)
    rng.shuffle(bars_order)
    pairs = []
    for bars in bars_order:
        group = result["candidatesByBars"][str(bars)]
        if not group["top"] or not group["baselineTop"]:
            continue
        baseline, challenger = group["baselineTop"][0], group["top"][0]
        keys = ("startA","startB","duration","ratio")
        if all(abs(baseline[k]-challenger[k]) < 1e-6 for k in keys):
            continue  # no meaningful comparison if both rankings chose same plan
        sides = [("baseline",baseline),("challenger",challenger)]
        rng.shuffle(sides)
        pairs.append((bars,sides))
    return pairs


def make_session(result, sources, output, stretch, seed, decoder=decode):
    output=Path(output).resolve()
    if output.exists():
        raise FileExistsError("Session already exists: "+str(output))
    output.parent.mkdir(parents=True,exist_ok=True)
    pairs=choose(result,seed)
    if not pairs:
        raise ValueError("No distinct eligible comparison pairs")
    trials, rows = [], []
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp)/"session"
        staging.mkdir()
        for index,(bars,arms) in enumerate(pairs):
            # Both arms must succeed, otherwise no partial/misleading session.
            signals=[render(sources[0][0],sources[1][0],cue,bars,
                            sources[0][1],sources[1][1],stretch,decoder)
                     for _,cue in arms]
            signals,gains=normalize_pair(signals)
            trial={"id":index,"clips":[]}
            row={"bars":bars,"arms":{}}
            for slot,((name,cue),signal,gain) in enumerate(zip(arms,signals,gains),1):
                clip=f"{index:04d}-{slot}.wav"
                path=staging/clip
                metrics=write_wav(path,signal)
                trial["clips"].append(clip)
                row["arms"][name]=dict(clip=clip,cue=cue,metrics=metrics,
                                       sha256=sha256(path),gain=float(gain))
            trials.append(trial)
            rows.append(row)
        for (path, _), aid in zip(sources, result["recordingIds"]):
            if sha256(path)!=aid:
                raise ValueError("Recording changed during rendering")
        public={"trials":trials,"choices":["A","B","tie","neither"],"dimension":"overall_preference"}
        private={"rows":rows,"recordingIds":result["recordingIds"],"seed":seed,
                 "scope":"experimental V3 vs V6 cue selection on common eligible set",
                 "automation":"incoming 30ms rise, outgoing final 12.5% fade, no EQ, 5s tail",
                 "levelMatch":"pairwise full-clip RMS, common sample peak ceiling",
                 "measurementAvailability":{"renderedBeatAlignment":"not_measured",
                     "vocalCollision":"not_measured","bassCollision":"not_measured"},
                 "productionPromotion":False}
        for name,data in (("blind-trials.json",public),("private-results.json",private)):
            (staging/name).write_text(json.dumps(data,indent=2,allow_nan=False))
        staging.rename(output)
    return len(trials)


def summary(root):
    raw=(root/"blind-trials.json").read_bytes()
    public=json.loads(raw)
    private=json.loads((root/"private-results.json").read_text())
    key=hashlib.sha256(raw).hexdigest()
    db_path=root/"ratings.sqlite"
    if not db_path.is_file():
        raise ValueError("No ratings recorded")
    with sqlite3.connect(db_path) as db:
        votes=dict(db.execute("SELECT trial, choice FROM votes WHERE session=?", (key,)))
    total=len(public["trials"])
    if len(votes)!=total:
        return dict(rated=len(votes),total=total,status="incomplete",productionPromotion=False)
    outcomes=[]
    for trial in public["trials"]:
        row=private["rows"][trial["id"]]
        vote=votes[trial["id"]]
        if vote in ("tie","neither"):
            outcome=vote
        else:
            if vote not in ("A","B"):
                raise ValueError("Invalid vote")
            clip=trial["clips"][vote=="B"]
            names=[name for name,arm in row["arms"].items() if arm["clip"]==clip]
            if len(names)!=1:
                raise ValueError("Invalid private mapping")
            outcome=names[0]
        outcomes.append(dict(bars=row["bars"],preferred=outcome))
    return dict(rated=total,total=total,outcomes=sorted(outcomes,key=lambda x:x["bars"]),
                status="exploratory_single_pair",productionPromotion=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    create=sub.add_parser("create")
    for name in ("grids","vocals","analysis_dir","library","a","b","output"):
        create.add_argument(name)
    report=sub.add_parser("summary")
    report.add_argument("output",type=Path)
    args=p.parse_args()
    if args.command=="summary":
        print(json.dumps(summary(args.output),indent=2))
        return
    # Imports are deliberately local: the summary requires no DSP dependencies.
    try:
        from cue_search_v6 import search
    except ModuleNotFoundError as e:
        if e.name!="cue_search_v6":
            raise
        from audio_engine.cue_search_v6 import search
    from audio_engine.preview_dsp import stretch
    result=search(args.grids,args.vocals,args.analysis_dir,args.a,args.b)
    sources=[recording(args.library,args.analysis_dir,aid) for aid in (args.a,args.b)]
    count=make_session(result,sources,args.output,stretch,secrets.randbits(64))
    print(json.dumps(dict(status="ready",blindPairs=count,output=args.output)))


if __name__=="__main__":
    main()
