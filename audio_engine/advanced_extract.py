"""Batch advanced evidence for authorized files; optional local models, no network audio."""
import argparse
import importlib.metadata
import json
import math
from pathlib import Path
from statistics import mean, median
import subprocess
import tempfile
import time

from audio_engine.advanced import advanced_root, VERSION, file_hash, digest, validate
from audio_engine.library import analysis_root, input_root, files_in

# Based on MixLab's existing bar-feature change experiment; no semantic labels inferred.
def boundaries(analysis,downbeats):
    f=analysis.get("features",{})
    step=f.get("frameStepSeconds",0)
    if not step or step<=0:return []
    columns=[f.get("rms",[]),f.get("onsetStrength",[]),
             *[f.get("frequencyBands",{}).get(k,[]) for k in ("bass","lowMid","mid","highMid","high")]]
    if not columns[0] or any(len(c)!=len(columns[0]) for c in columns):return []
    bars=[]
    for start,end in zip(downbeats,downbeats[1:]):
        i,j=math.ceil(start/step),math.ceil(end/step)
        if j-i<3 or j>len(columns[0]):
            bars.append(None);continue
        bars.append([20*math.log10(max(mean(columns[0][i:j]),1e-8)),
                     *[mean(c[i:j]) for c in columns[1:]]])
    valid=[b for b in bars if b is not None]
    if len(valid)<8:return []
    centers=[median(b[k] for b in valid) for k in range(len(valid[0]))]
    scales=[max(.05,median(abs(b[k]-centers[k]) for b in valid)) for k in range(len(centers))]
    output=[]
    for i in range(4,len(bars)-3):
        group=bars[i-4:i+4]
        if any(b is None for b in group):continue
        change=[(mean(b[k] for b in group[4:])-mean(b[k] for b in group[:4]))/scales[k] for k in range(len(scales))]
        novelty=math.sqrt(mean(min(abs(x),5)**2 for x in change))
        if novelty>=.5:
            output.append({"seconds":downbeats[i],"score":min(1,novelty/3),
                           "label":"energy_rise" if change[0]>1 else "energy_fall" if change[0]<-1 else "texture_change",
                           "source":"bar_feature_change"})
    # Suppress nearby candidates; no claim of intro/chorus classification.
    selected=[]
    for row in sorted(output,key=lambda r:-r["score"]):
        if all(abs(row["seconds"]-r["seconds"])>=4 for r in selected):selected.append(row)
    return sorted(selected,key=lambda r:r["seconds"])


def index_export(path):
    if path is None:return {}
    data=json.loads(path.read_text())
    rows=data.get("tracks",[]) if isinstance(data,dict) else data
    result={}
    for row in rows:
        aid=row["audioId"]
        if aid in result:raise ValueError("Duplicate recording in research export")
        result[aid]=row
    return result


def beat_model(checkpoint):
    from beat_this.inference import File2Beats
    model=File2Beats(checkpoint_path=str(checkpoint.resolve()),device="cpu",dbn=False)
    provider={"model":"beat-this","revision":file_hash(checkpoint),
              "package":importlib.metadata.version("beat-this")}
    def infer(path):
        beats,downbeats=model(str(path))
        return beats.tolist(),downbeats.tolist(),provider
    return infer


def stem_evidence(path, repo, model, executable, revision=None):
    """Opt-in Demucs CLI with local repository; validate reconstruction before use."""
    import numpy as np
    import soundfile as sf
    names=("drums","bass","other","vocals")
    # Repository file hashes bind separation to exact local configuration/checkpoints.
    if revision is None:
        files=sorted(p for p in repo.rglob("*") if p.is_file())
        revision=digest([[str(p.relative_to(repo)),file_hash(p)] for p in files])
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([str(executable),"-m","demucs.separate","--repo",str(repo),
                        "-n",model,"-d","cpu","--float32","--out",temp,str(path)],
                       check=True,timeout=1800)
        folder=Path(temp)/model/path.stem
        original=np.frombuffer(subprocess.check_output(
            ["ffmpeg","-v","error","-nostdin","-i",str(path),"-f","f32le","-ar","44100","-ac","2","-"],
            timeout=180),dtype=np.float32).reshape(-1,2)
        stems=[]
        for name in names:
            data,rate=sf.read(folder/(name+".wav"),dtype="float32",always_2d=True)
            if rate!=44100 or data.shape[1]!=2 or not np.isfinite(data).all():raise ValueError("Invalid stem format")
            stems.append(data)
        lengths=[len(original),*[len(v) for v in stems]]
        if max(lengths)-min(lengths)>441 or min(lengths)<4410:raise ValueError("Stem length mismatch")
        n=min(lengths);original=original[:n];stems=[s[:n] for s in stems]
        combined=sum(stems)
        rms=lambda v:float(np.sqrt(np.mean(v*v,dtype=np.float64)))
        snr=20*math.log10(max(rms(original),1e-12)/max(rms(original-combined),1e-12))
        corr=float(np.corrcoef(original[::10].ravel(),combined[::10].ravel())[0,1])
        if not math.isfinite(corr) or snr<20 or corr<.99:raise ValueError("Stem reconstruction gate failed")
        count=n//4410
        envelope=[rms(stems[-1][i*4410:(i+1)*4410])/max(rms(original[i*4410:(i+1)*4410]),1e-8) for i in range(count)]
        return {"provider":{"model":"demucs:"+model,"revision":revision},"snrDb":snr,
                "correlation":corr,"step":.1,"vocalRelative":envelope}


def extract(path,analysis_path,beat_provider,cue_export,stem_provider=None):
    audio_id=file_hash(path)
    analysis_hash=file_hash(analysis_path)
    analysis=json.loads(analysis_path.read_text())
    if analysis["audioId"]!=audio_id:raise ValueError("Analysis recording mismatch")
    beats,down,provider=beat_provider(path)
    cue=cue_export.get(audio_id)
    if cue and (abs(cue["duration"]-analysis["duration"])>.05 or not cue.get("model") or not cue.get("revision")):
        raise ValueError("Cue provenance or duration mismatch")
    record={"audioId":audio_id,"analysisHash":analysis_hash,"version":VERSION,
            "duration":analysis["duration"],"provider":provider,"beats":beats,"downbeats":down,
            "boundaries":boundaries(analysis,down),
            "cues":[{"seconds":c["seconds"],"score":c["modelScore"],"model":cue["model"],"revision":cue["revision"]}
                    for c in cue.get("cues",[])] if cue else []}
    if stem_provider:record["stems"]=stem_provider(path)
    if file_hash(path)!=audio_id or file_hash(analysis_path)!=analysis_hash:raise ValueError("Input changed during model processing")
    return validate(record,audio_id,analysis["duration"],analysis_hash)


def main():
    parser=argparse.ArgumentParser()
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--beat-checkpoint",type=Path)
    source.add_argument("--beat-export",type=Path,help="Existing Beat This research JSON")
    parser.add_argument("--cue-export",type=Path,help="Existing CUE-DETR research JSON")
    parser.add_argument("--demucs-repo",type=Path,help="Optional local Demucs model repository")
    parser.add_argument("--demucs-python",type=Path)
    parser.add_argument("--demucs-model",default="htdemucs")
    parser.add_argument("--watch",action="store_true")
    parser.add_argument("--interval",type=int,default=30)
    args=parser.parse_args()
    if args.interval<5:parser.error("interval must be at least 5 seconds")
    if args.demucs_repo and not args.demucs_python:parser.error("Demucs interpreter required")
    if args.beat_checkpoint and not args.beat_checkpoint.is_file():parser.error("Local checkpoint required")
    if args.demucs_repo and not args.demucs_repo.is_dir():parser.error("Local Demucs model directory required")
    # The CLI itself only observes authorized audio; no URL inputs.
    checkpoint=args.beat_checkpoint
    cue=index_export(args.cue_export)
    beat_rows=index_export(args.beat_export)
    def exported(path):
        row=beat_rows[file_hash(path)]
        return row["beats"],row["downbeats"],{"model":row["model"],"revision":file_hash(args.beat_export)}
    infer=beat_model(checkpoint) if checkpoint else exported
    stem_revision=digest([[str(p.relative_to(args.demucs_repo)),file_hash(p)] for p in sorted(args.demucs_repo.rglob("*")) if p.is_file()]) if args.demucs_repo else None
    stems=(lambda path:stem_evidence(path,args.demucs_repo,args.demucs_model,args.demucs_python,stem_revision)) if args.demucs_repo else None
    cache_revision=digest({"code":file_hash(Path(__file__)),"beat":file_hash(checkpoint or args.beat_export),
                           "cues":file_hash(args.cue_export) if args.cue_export else None,
                           "stems":stem_revision,
                           "model":args.demucs_model if stems else None})
    output=advanced_root();output.mkdir(parents=True,exist_ok=True)
    seen={}
    while True:
        failed=0
        for path in files_in(input_root()):
            aid=signature=base_revision=None
            try:
                stat=path.stat()
                signature=(stat.st_size,stat.st_mtime_ns)
                old=seen.get(path)
                aid=old[0] if old and old[1]==signature else file_hash(path)
                base=analysis_root()/(aid+".json")
                if not base.is_file():continue
                base_revision=base.stat().st_mtime_ns
                if old==(aid,signature,base_revision):continue
                dest=output/(aid+".json")
                if dest.is_file():
                    try:
                        cached=json.loads(dest.read_text())
                        if cached.get("cacheRevision")==cache_revision and cached.get("analysisHash")==file_hash(base):
                            validate(cached,aid,cached["duration"],file_hash(base));seen[path]=(aid,signature,base_revision);continue
                    except (ValueError,KeyError,TypeError,OSError):
                        pass
                row=extract(path,base,infer,cue,stems)
                row["cacheRevision"]=cache_revision
                with tempfile.NamedTemporaryFile("w",dir=output,delete=False) as f:
                    tmp=Path(f.name)
                    json.dump(row,f,allow_nan=False)
                try:tmp.replace(dest)
                finally:tmp.unlink(missing_ok=True)
                seen[path]=(aid,signature,base_revision)
                print("ADVANCED",aid,flush=True)
            except Exception as exc:
                failed+=1
                # Do not retry unchanged invalid inputs forever; restart after fixing models.
                if base_revision is not None:
                    seen[path]=(aid,signature,base_revision)
                print("ADVANCED_FAILED",path.name,type(exc).__name__,str(exc),flush=True)
        if not args.watch:return int(bool(failed))
        time.sleep(args.interval)


if __name__=="__main__":
    raise SystemExit(main())
