"""Real background worker smoke test with generated non-musical click signals."""
import math
import json
import os
from pathlib import Path
import struct
import tempfile
import wave

from fastapi.testclient import TestClient
from backend import audio_api, job_worker, main
from backend.jobs import JobStore
from audio_engine.advanced import file_hash


def generate(path, gain):
    rate = 22050
    # A short decaying test pulse every half second; no musical material.
    click = [int(gain * math.exp(-i/200) * math.sin(2*math.pi*440*i/rate))
             for i in range(1400)]
    period = click + [0]*(rate//2-len(click))
    data = struct.pack("<"+"h"*len(period), *period)
    with wave.open(str(path),"wb") as out:
        out.setparams((1,2,rate,0,"NONE",""))
        out.writeframes(data*72)


def main_smoke():
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        audio_api.INPUT=root/"input"
        audio_api.ANALYSIS=root/"analysis"
        os.environ.update(MIXLAB_AUDIO_INPUT=str(audio_api.INPUT),
                          MIXLAB_AUDIO_ANALYSIS=str(audio_api.ANALYSIS),
                          MIXLAB_JOB_DIR=str(root/"jobs"))
        audio_api.INPUT.mkdir()
        generate(audio_api.INPUT/"fixture-a.wav", 12000)
        generate(audio_api.INPUT/"fixture-b.wav", 9000)
        store=JobStore()
        assert job_worker.discover(store)==2
        assert job_worker.run_one(store) and job_worker.run_one(store)
        assert store.health()["counts"]["succeeded"]==2,store.health()
        assert job_worker.discover(JobStore())==0
        with TestClient(main.app) as client:
            tracks=client.get("/api/audio/library").json()["tracks"]
            assert len(tracks)==2
            a,b=[r["audioId"] for r in tracks]
            plan=client.get(f"/api/audio/transition/{a}/{b}")
            assert plan.status_code==200, plan.text
            cue=plan.json()
            payload={"a":a,"b":b,"technique":"SMOOTH","planId":cue["planId"]}
            created=client.post("/api/audio/jobs/render",json=payload)
            assert created.status_code==202,created.text
            job_id=created.json()["id"]
            # New store instance represents the separate worker process's DB connection.
            assert job_worker.run_one(JobStore())
            state=client.get("/api/audio/jobs/"+job_id).json()
            assert state["status"]=="succeeded",state
            wav=client.get("/api/audio/jobs/"+job_id+"/wav")
            assert wav.status_code==200 and wav.content[:4]==b"RIFF",wav.status_code
            cached=client.post("/api/audio/jobs/render",json=payload).json()
            assert cached["id"]==job_id and cached["status"]=="succeeded"
            print("SMOKE PASSED: two real analyses, one queued render, WAV retrieval, cache hit",
                  len(wav.content),"bytes")
            # Test the challenger with the known generated pulse timing, NOT model inference.
            advanced=root/"advanced";advanced.mkdir()
            os.environ.update(MIXLAB_ADVANCED_ENABLED="1",MIXLAB_ADVANCED_ANALYSIS=str(advanced))
            for track in tracks:
                aid=track["audioId"]
                base=audio_api.ANALYSIS/(aid+".json")
                duration=track["duration"]
                beats=[i*.5 for i in range(int(duration*2)+1)]
                row={"version":"1.0","audioId":aid,"analysisHash":file_hash(base),
                     "duration":duration,"provider":{"model":"synthetic-known-grid","revision":"fixture"},
                     "beats":beats,"downbeats":beats[::4],"boundaries":[],"cues":[]}
                (advanced/(aid+".json")).write_text(json.dumps(row))
            comparison=client.get(f"/api/audio/advanced/{a}/{b}").json()
            assert comparison["status"]=="experimental_candidate",comparison
            challenger=comparison["candidate"]
            exp=client.post("/api/audio/jobs/render",json={
                "a":a,"b":b,"technique":challenger["suggested"],
                "planId":challenger["planId"],"mode":"experimental"})
            assert exp.status_code==202,exp.text
            jid=exp.json()["id"];assert job_worker.run_one(JobStore())
            assert client.get("/api/audio/jobs/"+jid).json()["status"]=="succeeded"
            assert client.get("/api/audio/jobs/"+jid+"/wav").content[:4]==b"RIFF"
            print("SMOKE PASSED: experimental known-grid challenger render (no AI model run)")


if __name__=="__main__":
    main_smoke()
