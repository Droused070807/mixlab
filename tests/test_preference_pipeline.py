import unittest
import tempfile
from pathlib import Path
import json
import wave
from contextlib import closing
from scripts.blind_listen import session, database, summarize
from scripts.preference_learning import load, evaluate, fit, probability
from scripts.render_benchmark import metrics


class TestPhase2(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_feedback_pipeline(self):
        tmp_path = Path(self.temp.name)
        trials, rows = [], []
        for i in range(50):
            clips = [f"{i:04d}-1.wav", f"{i:04d}-2.wav"]
            arms = {}
            for j, clip in enumerate(clips):
                path = tmp_path / clip
                with wave.open(str(path), "wb") as w:
                    w.setparams((2, 2, 8000, 0, "NONE", "not compressed"))
                    w.writeframes((b"\x00\x10" if j == 0 else b"\x00\x01") * 160)
                arms[("baseline", "challenger")[j]] = {"clip": clip, "metrics": metrics(path)}
            trials.append({"id": i, "clips": clips})
            rows.append({"a": f"a{i}", "b": f"b{i}", "arms": arms})
        (tmp_path/"blind-trials.json").write_text(json.dumps({"trials": trials}))
        (tmp_path/"private-results.json").write_text(json.dumps({"rows": rows}))
        key, _ = session(tmp_path.resolve())
        with closing(database(tmp_path)) as db:
            with db:
                db.executemany("INSERT INTO votes VALUES (?,?,?)", [(key,i,"A") for i in range(50)])
        assert summarize(tmp_path.resolve())["counts"]["baseline"] == 50
        examples = load([tmp_path,tmp_path])
        assert len(examples) == 50
        report = evaluate(examples)
        assert report["status"] == "research_only"
        assert report["beatsChance"]
        assert report["productionPromotion"] is False


    def test_shared_recordings_block_validation(self):
        rows = [(("hub",str(i)), [1,0,0,0], 1) for i in range(100)]
        assert evaluate(rows)["status"] == "insufficient_independent_feedback"


    def test_pair_reversal(self):
        w = fit([(("a","b"), [1,0,0,0], 1)]*40)
        assert probability(w,[1,0,0,0]) > .5
        assert abs(probability(w,[1,0,0,0])+probability(w,[-1,0,0,0])-1)<1e-10
