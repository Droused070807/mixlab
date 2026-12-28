"""Explicit challenger endpoint. Legacy recommendation and plan APIs stay unchanged."""
import json
import os
from fastapi import APIRouter, HTTPException
from backend import audio_api
from audio_engine.advanced import advanced_root, candidates, digest, file_hash, validate

router=APIRouter(prefix="/api/audio/advanced",tags=["experimental audio"])


def enabled():
    return os.getenv("MIXLAB_ADVANCED_ENABLED")=="1"


def load(aid):
    base=audio_api.load_analysis(aid)
    path=audio_api.resolve_audio(base)
    # Full content identity is checked by extractor; recheck revision, not a name.
    analysis=audio_api.ANALYSIS/(aid+".json")
    artifact=advanced_root()/(aid+".json")
    if not artifact.is_file():raise HTTPException(404,"Advanced analysis unavailable for this recording.")
    try:
        if file_hash(path)!=aid:raise ValueError("Recording content changed")
        raw=artifact.read_bytes()
        record=validate(json.loads(raw),aid,base["duration"],file_hash(analysis))
        stat=path.stat()
        revision=[aid,stat.st_size,stat.st_mtime_ns,digest(json.loads(raw))]
        return path,record,revision
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise HTTPException(409,"Advanced analysis is stale or invalid. Re-run the local extractor.") from exc


def prepare(a,b):
    if not enabled():raise HTTPException(403,"Experimental audio is disabled.")
    if a==b:raise HTTPException(422,"Choose two different recordings.")
    left,right=load(a),load(b)
    choices=candidates(left[1],right[1])
    if not choices:raise HTTPException(422,"No supported four-bar candidate passed timing checks.")
    best=choices[0]
    token=digest([left[2],right[2],best])
    return [left[0],right[0]],{**best,"planId":token,"candidateCount":len(choices)}


@router.get("/status")
def status():
    return {"enabled":enabled(),"mode":"experimental"}


@router.get("/{a}/{b}")
def compare(a:str,b:str):
    if not enabled():return {"status":"disabled","candidate":None,"baseline":None}
    baseline=None
    try:baseline=audio_api.prepare_pair(a,b)[1]
    except HTTPException:pass
    try:
        _,cue=prepare(a,b)
        return {"status":"experimental_candidate","candidate":cue,"baseline":baseline,
                "rendered":False,"listenerValidated":False}
    except HTTPException as exc:
        return {"status":"unavailable" if exc.status_code==404 else "review_required",
                "reason":str(exc.detail),"candidate":None,"baseline":baseline}
