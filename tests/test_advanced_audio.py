import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave

from fastapi.testclient import TestClient
from audio_engine.advanced import candidates, validate, file_hash
from audio_engine.advanced_extract import extract, boundaries
from backend import audio_api, main, job_worker
from backend.jobs import JobStore


def evidence(aid,analysis_hash="fixture",spacing=.5,stems=None):
    duration=80
    beats=[i*spacing for i in range(int(duration/spacing)+1)]
    data={"version":"1.0","audioId":aid,"analysisHash":analysis_hash,
          "duration":duration,"provider":{"model":"fixture","revision":"fixture"},
          "beats":beats,"downbeats":beats[::4],
          "boundaries":[{"seconds":20,"score":1},{"seconds":56,"score":1}],
          "cues":[{"seconds":20,"score":.8,"model":"fixture","revision":"fixture"},
                  {"seconds":56,"score":.9,"model":"fixture","revision":"fixture"}]}
    if stems is not None:data["stems"]=stems
    return data


def stems(value):
    return {"provider":{"model":"fixture","revision":"fixture"},"snrDb":30,
            "correlation":.999,"step":.1,"vocalRelative":[value]*800}


class CandidateTests(TestCase):
    def test_directional_grid_and_unknown_vocal_evidence(self):
        a,b=evidence("a"),evidence("b")
        rows=candidates(a,b)
        self.assertTrue(rows)
        best=rows[0]
        self.assertGreaterEqual(best["startA"],28)
        self.assertLessEqual(best["startB"],44)
        self.assertEqual(best["beatDriftP95Ms"],0)
        self.assertIsNone(best["vocalCollisionPct"])
        self.assertEqual(best["suggested"],"SMOOTH")
        self.assertFalse(best["approved"])
        self.assertEqual(candidates(a,a),[])
        self.assertEqual(candidates(a,evidence("b",spacing=.65)),[])

    def test_vocal_collision_only_with_validated_envelopes(self):
        a,b=evidence("a",stems=stems(.2)),evidence("b",stems=stems(.3))
        for r in (a,b):validate(r,r["audioId"],80,"fixture")
        best=candidates(a,b)[0]
        self.assertEqual(best["vocalCollisionPct"],100)
        self.assertEqual(best["suggested"],"CUT")
        b["stems"]=stems(.01)
        self.assertEqual(candidates(a,b)[0]["vocalCollisionPct"],0)
        b["stems"]["snrDb"]=10
        with self.assertRaises(ValueError):validate(b,"b",80,"fixture")

    def test_reject_bad_grids_hash_and_provenance(self):
        a=evidence("a")
        with self.assertRaises(ValueError):validate(a,"a",80,"changed")
        a["downbeats"]=[i+.2 for i in range(0,80,2)]
        self.assertEqual(candidates(a,evidence("b")),[])
        a["beats"][1]=float("nan")
        with self.assertRaises(ValueError):validate(a,"a",80,"fixture")

    def test_structure_change_detected_without_claiming_semantics(self):
        n=1600
        analysis={"features":{"frameStepSeconds":.05,
          "rms":[.01]*800+[.3]*800,"onsetStrength":[.1]*800+[.8]*800,
          "frequencyBands":{k:[.1]*n for k in ("bass","lowMid","mid","highMid","high")}}}
        rows=boundaries(analysis,list(range(0,81,2)))
        self.assertTrue(any(abs(r["seconds"]-40)<=4 for r in rows))
        self.assertTrue(all(r["source"]=="bar_feature_change" for r in rows))


class AdvancedApiTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        inputs=self.root/"input";analysis=self.root/"analysis";advanced=self.root/"advanced"
        for p in (inputs,analysis,advanced):p.mkdir()
        self.addCleanup(patch.stopall)
        patch.multiple(audio_api,INPUT=inputs,ANALYSIS=analysis).start()
        patch.dict(os.environ,{"MIXLAB_ADVANCED_ENABLED":"1","MIXLAB_ADVANCED_ANALYSIS":str(advanced),
                              "MIXLAB_JOB_DIR":str(self.root/"jobs")}).start()
        ids=[]
        for i in (1,2):
            path=inputs/(str(i)+".wav")
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,8000,0,"NONE",""))
                w.writeframes(bytes([i,0])*8000*80)
            aid=file_hash(path);ids.append(aid)
            base={"audioId":aid,"filename":path.name,"duration":80,"beats":[j*.5 for j in range(161)]}
            p=analysis/(aid+".json");p.write_text(json.dumps(base))
            row=extract(path,p,lambda _: (evidence(aid)["beats"],evidence(aid)["downbeats"],
                        {"model":"fixture","revision":"fixture"}),{})
            (advanced/(aid+".json")).write_text(json.dumps(row))
        self.a,self.b=ids
        self.client=TestClient(main.app);self.addCleanup(self.client.close)

    def test_disabled_default_missing_and_stale(self):
        route=f"/api/audio/advanced/{self.a}/{self.b}"
        with patch.dict(os.environ,{"MIXLAB_ADVANCED_ENABLED":"0"}):
            self.assertEqual(self.client.get(route).json()["status"],"disabled")
        self.assertEqual(self.client.get(route).json()["status"],"experimental_candidate")
        p=audio_api.ANALYSIS/(self.a+".json");p.write_text(p.read_text()+" ")
        result=self.client.get(route).json()
        self.assertEqual(result["status"],"review_required")
        self.assertIsNotNone(result["baseline"])

    def test_separate_experimental_job_and_legacy_unchanged(self):
        route=f"/api/audio/advanced/{self.a}/{self.b}"
        row=self.client.get(route).json()
        self.assertFalse(row["listenerValidated"])
        self.assertEqual(row["baseline"],self.client.get(f"/api/audio/transition/{self.a}/{self.b}").json())
        cue=row["candidate"]
        data={"a":self.a,"b":self.b,"technique":cue["suggested"],"planId":cue["planId"]}
        self.assertEqual(self.client.post("/api/audio/jobs/render",json=data).status_code,409)
        resp=self.client.post("/api/audio/jobs/render",json={**data,"mode":"experimental"})
        self.assertEqual(resp.status_code,202)
        jid=resp.json()["id"]
        def fake(args,timeout):
            self.assertEqual(json.loads(args[4])["planId"],cue["planId"])
            with wave.open(str(args[-1]),"wb") as w:
                w.setparams((2,2,44100,0,"NONE",""));w.writeframes(bytes(400))
        with patch.object(job_worker,"run_command",side_effect=fake):
            self.assertTrue(job_worker.run_one(JobStore()))
        self.assertEqual(self.client.get(f"/api/audio/jobs/{jid}").json()["status"],"succeeded")
        self.assertEqual(self.client.get(f"/api/audio/jobs/{jid}/wav").status_code,200)
        with patch.dict(os.environ,{"MIXLAB_ADVANCED_ENABLED":"0"}):
            self.assertEqual(self.client.get(f"/api/audio/jobs/{jid}/wav").status_code,403)
