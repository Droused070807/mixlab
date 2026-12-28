"""Synthetic-only coverage for the experimental blind renderer."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import numpy as np

from scripts.listen_v6 import (SR, choose, make_session, mix_signal, normalize_pair,
                               recording, require_length, summary, validate_cue)


def cue(bars, start=1.):
    return dict(startA=start,startB=2.,duration=1.,ratio=1.,bars=bars)


def plans(aid="a"*64,bid="b"*64):
    return dict(recordingIds=[aid,bid],candidatesByBars={
        str(b):dict(top=[cue(b,2.)],baselineTop=[cue(b)]) for b in (8,16,32)})


def fake_decode(path,start,duration):
    return np.full((round(duration*SR),2),.1,dtype=np.float32)


class TestV6Listening(unittest.TestCase):
    def test_randomized_reproducible(self):
        self.assertEqual(choose(plans(),42),choose(plans(),42))
        orders={tuple((b,tuple(n for n,_ in a)) for b,a in choose(plans(),i))
                for i in range(16)}
        self.assertGreater(len(orders),1)

    def test_identical_plan_omitted(self):
        d=plans()
        d["candidatesByBars"]["8"]["top"]=[cue(8)]
        self.assertEqual(len(choose(d,42)),2)

    def test_cue_bounds(self):
        with self.assertRaises(ValueError):
            validate_cue(cue(8),8,3,4)
        with self.assertRaises(ValueError):
            validate_cue({**cue(8),"ratio":float("nan")},8,30,30)

    def test_short_decode_rejected(self):
        with self.assertRaises(ValueError):
            require_length(np.zeros((10,2)),11)

    def test_late_exit(self):
        x=np.ones((SR,2),dtype=np.float32)*.2
        y=np.ones((SR*2,2),dtype=np.float32)*.1
        mix=mix_signal(x,y,SR)
        self.assertAlmostEqual(float(mix[SR//2,0]),.3,places=5)
        self.assertAlmostEqual(float(mix[SR-1,0]),.1,places=5)
        self.assertAlmostEqual(float(mix[SR+100,0]),.1,places=5)
        self.assertEqual(float(mix[-1,0]),0)

    def test_rms_match_and_peak(self):
        a=np.ones((100,2),dtype=np.float32)*.1
        b=a.copy()*4
        b[0]=2
        signals,gains=normalize_pair([a,b])
        self.assertAlmostEqual(float(np.mean(signals[0]**2)),
                               float(np.mean(signals[1]**2)),places=6)
        self.assertLessEqual(max(float(np.max(abs(s))) for s in signals),.96001)
        self.assertNotEqual(gains[0],gains[1])

    def test_recording_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            library=root/"library"
            library.mkdir()
            source=library/"test.wav"
            source.write_bytes(b"synthetic fixture")
            aid=hashlib.sha256(source.read_bytes()).hexdigest()
            base=root/(aid+".json")
            base.write_text(json.dumps(dict(audioId=aid,filename=source.name,duration=10)))
            self.assertEqual(recording(library,root,aid),(source,10))
            source.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                recording(library,root,aid)
            base.write_text(json.dumps(dict(audioId=aid,filename="../outside.wav",duration=10)))
            with self.assertRaises(ValueError):
                recording(library,root,aid)

    def test_complete_session_and_private_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a,b=root/"a",root/"b"
            a.write_bytes(b"a")
            b.write_bytes(b"b")
            output=root/"session"
            result=plans(hashlib.sha256(b"a").hexdigest(),hashlib.sha256(b"b").hexdigest())
            sources=[(a,20),(b,20)]
            self.assertEqual(make_session(result,sources,output,lambda x,r:x,42,fake_decode),3)
            raw=(output/"blind-trials.json").read_bytes()
            self.assertNotIn(b"baseline",raw)
            self.assertNotIn(b"challenger",raw)
            private=json.loads((output/"private-results.json").read_text())
            public=json.loads(raw)
            with sqlite3.connect(output/"ratings.sqlite") as db:
                db.execute("CREATE TABLE votes (session TEXT, trial INTEGER, choice TEXT)")
                key=hashlib.sha256(raw).hexdigest()
                row=private["rows"][0]
                flag="A" if row["arms"]["challenger"]["clip"]==public["trials"][0]["clips"][0] else "B"
                db.execute("INSERT INTO votes VALUES (?,?,?)",(key,0,flag))
            self.assertEqual(summary(output)["status"],"incomplete")
            with sqlite3.connect(output/"ratings.sqlite") as db:
                db.executemany("INSERT INTO votes VALUES (?,?,?)",[(key,1,"tie"),(key,2,"neither")])
            report=summary(output)
            self.assertEqual({r["preferred"] for r in report["outcomes"]},{"challenger","tie","neither"})
            with self.assertRaises(FileExistsError):
                make_session(result,sources,output,lambda x,r:x,42,fake_decode)

    def test_failed_render_no_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"session"
            with self.assertRaises(ValueError):
                make_session(plans(),[(None,20),(None,20)],output,lambda x,r:x,42,
                             lambda *args:np.zeros((1,2)))
            self.assertFalse(output.exists())


if __name__=="__main__":
    unittest.main()
