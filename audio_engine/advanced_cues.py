"""Batch CUE-DETR inference from local checkpoints and authorized audio only.

Adapted from MixLab's own cue_research.py; keep its 355-frame windows and
four-second candidate suppression. Model scores are not calibrated.
"""
import argparse
import json
from pathlib import Path
import tempfile

from audio_engine.advanced import file_hash, digest
from audio_engine.library import input_root, files_in


def tree_revision(path):
    return [[str(p.relative_to(path)),file_hash(p)] for p in sorted(path.rglob("*")) if p.is_file()]


def estimate(path, model, processor, revision):
    import librosa
    import numpy as np
    import torch
    from matplotlib import cm
    sr,hop=22050,512
    y,_=librosa.load(path,sr=sr)
    if not len(y) or not np.isfinite(y).all() or np.max(abs(y))<1e-7:raise ValueError("Invalid signal")
    duration=len(y)/sr
    mel=librosa.feature.melspectrogram(y=y,sr=sr,n_fft=2048,hop_length=hop)
    arr=librosa.power_to_db(mel,ref=np.max)[::-1]
    mapper=cm.ScalarMappable(cmap="viridis")
    mapper.set_clim(arr.min(),arr.max())
    image=mapper.to_rgba(arr,bytes=True)[:,:,:3]
    width=image.shape[1];window=355;padding=266;stride=88.75
    count=int(np.floor((width+padding)/stride))
    ranked=[]
    for start in range(0,count,4):
        images=[];borders=[]
        for i in range(start,min(start+4,count)):
            left=int(np.floor(i*stride))-padding;right=left+window
            segment=image[:,max(0,left):min(width,right)]
            segment=np.pad(segment,((0,0),(max(0,-left),max(0,right-width)),(0,0)),mode="linear_ramp")
            if segment.shape[1]!=window:raise ValueError("Invalid model window")
            images.append(segment);borders.append(left)
        encoded=processor.preprocess(images,do_resize=False,return_tensors="pt")
        with torch.inference_mode():
            predictions=model(pixel_values=encoded["pixel_values"].to(model.device))
        processed=processor.post_process_object_detection(predictions,threshold=.5,
                     target_sizes=torch.tensor([[128,window]]*len(images)))
        for prediction,left in zip(processed,borders):
            centers=(prediction["boxes"][:,0]+prediction["boxes"][:,2])/2
            for center,score in zip(centers.tolist(),prediction["scores"].tolist()):
                t=(center+left)*hop/sr
                if 0<=t<=duration and np.isfinite(score):ranked.append((t,score))
    cues=[]
    for t,score in sorted(ranked,key=lambda x:-x[1]):
        if all(abs(t-c["seconds"])>=4 for c in cues):
            cues.append({"seconds":round(t,4),"modelScore":round(score,6)})
    return {"audioId":file_hash(path),"duration":duration,"model":"disco-eth/cue-detr",
            "revision":revision,"status":"EXPERIMENTAL","cues":sorted(cues,key=lambda c:c["seconds"])}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--model",required=True,type=Path)
    parser.add_argument("--processor",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--device",default="cpu")
    args=parser.parse_args()
    if not args.model.is_dir() or not args.processor.is_dir():parser.error("Local model and processor directories required")
    from transformers import DetrImageProcessor,DetrForObjectDetection
    revision=digest([tree_revision(args.model),tree_revision(args.processor),file_hash(Path(__file__))])
    processor=DetrImageProcessor.from_pretrained(str(args.processor.resolve()),local_files_only=True)
    model=DetrForObjectDetection.from_pretrained(str(args.model.resolve()),local_files_only=True,use_safetensors=True).to(args.device).eval()
    rows={}
    if args.output.is_file():
        rows={r["audioId"]:r for r in json.loads(args.output.read_text()) if r.get("revision")==revision}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    failed=0
    for path in files_in(input_root()):
        try:
            aid=file_hash(path)
            if aid in rows:continue
            row=estimate(path,model,processor,revision)
            if row["audioId"]!=aid:raise ValueError("Recording changed")
            rows[aid]=row
            with tempfile.NamedTemporaryFile("w",dir=args.output.parent,delete=False) as f:
                tmp=Path(f.name);json.dump(list(rows.values()),f,allow_nan=False)
            try:tmp.replace(args.output)
            finally:tmp.unlink(missing_ok=True)
            print("CUES",aid,flush=True)
        except Exception as exc:
            failed+=1;print("CUES_FAILED",path.name,type(exc).__name__,str(exc),flush=True)
    return int(bool(failed))


if __name__=="__main__":
    raise SystemExit(main())
