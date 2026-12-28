import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from backend.jobs import JobStore, LEASE_SECONDS, CACHE_SECONDS, digest
from backend import job_worker, audio_api
import test_audio_api


class QueueTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = 1000
        self.store = JobStore(self.root, clock=lambda:self.now)

    def test_deduplication_and_atomic_claim(self):
        def submit(_):
            return JobStore(self.root,clock=lambda:self.now).enqueue("analysis", {"relative":"a"})["id"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(submit, range(12)))
        self.assertEqual(len(set(ids)),1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(lambda _: self.store.claim(),range(4)))
        self.assertEqual(sum(c is not None for c in claims),1)
        job = next(c for c in claims if c)
        self.assertTrue(self.store.finish(job,result={"audioId":"a"}))
        self.assertEqual(JobStore(self.root).get(ids[0])["status"],"succeeded")

    def test_expired_claim_recovered_and_old_worker_fenced(self):
        enqueued = self.store.enqueue("analysis", {"relative":"a"})
        first = self.store.claim()
        self.now += LEASE_SECONDS+1
        second = self.store.claim()
        self.assertEqual(second["id"],enqueued["id"])
        self.assertEqual(second["attempts"],2)
        self.assertFalse(self.store.finish(first,result={"audioId":"stale"}))
        self.assertTrue(self.store.finish(second,result={"audioId":"current"}))
        self.assertEqual(self.store.get(enqueued["id"])["result"],{"audioId":"current"})

    def test_retry_backoff_cap_and_explicit_retry(self):
        row=self.store.enqueue("render",{"x":1})
        for attempt in range(1,4):
            job=self.store.claim()
            self.assertEqual(job["attempts"],attempt)
            self.store.finish(job,error="fixture",retryable=True)
            self.assertIsNone(self.store.claim())
            self.now += 5*2**(attempt-1)
        self.assertEqual(self.store.get(row["id"])["status"],"failed")
        self.store.enqueue("render",{"x":1},revive=True)
        self.assertEqual(self.store.claim()["attempts"],1)

    def test_health_and_expiring_cache(self):
        self.assertEqual(self.store.health()["status"],"worker_offline")
        self.store.heartbeat("test")
        self.assertEqual(self.store.health()["workers"],1)
        row=self.store.enqueue("render",{"x":1})
        art=self.root/"fixture.wav"
        art.write_bytes(b"RIFF")
        self.store.finish(self.store.claim(),result={"artifact":art.name})
        self.now += CACHE_SECONDS+1
        self.store.prune()
        self.assertIsNone(self.store.get(row["id"]))
        self.assertFalse(art.exists())
        self.assertEqual(self.store.health()["status"],"worker_offline")


class JobApiTests(TestCase):
    # Reuse the existing synthetic recording fixture without inheriting its tests.
    def setUp(self):
        self.fixture=test_audio_api.AudioApiTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client=self.fixture.client
        self.a,self.b=self.fixture.a,self.fixture.b
        self.root=self.fixture.root/"jobs"
        env=patch.dict(os.environ,{"MIXLAB_JOB_DIR":str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def submit(self):
        cue=self.client.get(f"/api/audio/transition/{self.a}/{self.b}").json()
        payload={"a":self.a,"b":self.b,"technique":"SMOOTH","planId":cue["planId"]}
        response=self.client.post("/api/audio/jobs/render",json=payload)
        self.assertEqual(response.status_code,202)
        return response.json(),payload

    def test_submit_poll_cache_and_stale_artifact(self):
        row,payload=self.submit()
        self.assertEqual(row["status"],"queued")
        self.assertEqual(self.client.post("/api/audio/jobs/render",json=payload).json()["id"],row["id"])
        store=JobStore(self.root)
        import wave
        def fake_render(args,timeout):
            with wave.open(str(args[-1]),"wb") as wav:
                wav.setparams((2,2,44100,0,"NONE",""))
                wav.writeframes(b"\0"*400)
        with patch.object(job_worker,"run_command",side_effect=fake_render) as call:
            self.assertTrue(job_worker.run_one(store))
            self.assertFalse(job_worker.run_one(store))
            self.assertEqual(call.call_count,1)
        status=self.client.get("/api/audio/jobs/"+row["id"]).json()
        self.assertEqual(status["status"],"succeeded")
        self.assertNotIn("artifact",status["result"])
        self.assertEqual(self.client.get("/api/audio/jobs/"+row["id"]+"/wav").content[:4],b"RIFF")
        self.assertEqual(self.client.post("/api/audio/jobs/render",json=payload).json()["status"],"succeeded")
        analysis=audio_api.ANALYSIS/(self.a+".json")
        data=json.loads(analysis.read_text());data["beats"]=[i*.49 for i in range(81)]
        analysis.write_text(json.dumps(data))
        self.assertEqual(self.client.get("/api/audio/jobs/"+row["id"]+"/wav").status_code,409)
        self.assertEqual(self.client.post("/api/audio/jobs/render",json=payload).status_code,409)

    def test_scan_dedup_and_changed_file(self):
        self.assertEqual(self.client.post("/api/audio/jobs/scan").json()["queued"],2)
        self.assertEqual(self.client.post("/api/audio/jobs/scan").json()["queued"],0)
        path=audio_api.INPUT/(self.a+".wav")
        path.write_bytes(path.read_bytes()+b"extra")
        self.assertEqual(self.client.post("/api/audio/jobs/scan").json()["queued"],1)
        self.assertEqual(self.client.get("/api/audio/jobs/health").json()["counts"]["queued"],3)

    def test_stale_render_fails_without_subprocess(self):
        row,_=self.submit()
        (audio_api.INPUT/(self.a+".wav")).unlink()
        with patch.object(job_worker,"run_command") as call:
            job_worker.run_one(JobStore(self.root))
        call.assert_not_called()
        self.assertEqual(self.client.get("/api/audio/jobs/"+row["id"]).json()["status"],"failed")
