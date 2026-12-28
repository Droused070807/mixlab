"""Synthetic regression tests; no real recordings required."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from audio_engine.cue_search_v6 import (BANDS, grid_indices, index, prepare, rank, search,
                           structural_evidence, vocal_evidence, windows)


def fixture(aid="a"*64, num_bars=40, beat_step=.5):
    duration = num_bars * 4 * beat_step + 6
    step = .1
    frames = round(duration/step)
    times = np.arange(frames)*step
    active = ((times//(4*beat_step*4)) % 2).astype(float)
    base = dict(audioId=aid, duration=duration,
                features=dict(frameStepSeconds=step, rms=(.1+.4*active).tolist(),
                              onsetStrength=(.5+active).tolist(),
                              frequencyBands={k:(.1+.1*active).tolist() for k in BANDS}))
    grid = dict(audioId=aid,
                beats=(np.arange(num_bars*4+1)*beat_step).tolist(),
                downbeats=(np.arange(num_bars+1)*4*beat_step).tolist())
    vocal = dict(audioId=aid, passed=True, snrDb=25., correlation=.999,
                 lengthDifferenceMs=0., step=step, vocalRelative=active.tolist())
    return base, grid, vocal


class CueSearchTests(unittest.TestCase):
    def test_novelty_and_recurrence(self):
        x = np.tile(np.repeat([0., 3.], 4), 4)[:, None]
        rows = structural_evidence(x)
        self.assertIsNone(rows[0]["novelty"])
        self.assertGreater(rows[4]["novelty"], .9)
        self.assertEqual(rows[4]["energyChange"], "rise")
        self.assertAlmostEqual(rows[4]["recurrence"], 1.)
        self.assertEqual(rows[8]["energyChange"], "fall")
        self.assertEqual(rows[2]["novelty"], None)

    def test_flat_texture_no_novelty(self):
        rows = structural_evidence(np.zeros((16, 7)))
        self.assertEqual(rows[8]["novelty"], 0)
        self.assertEqual(rows[8]["recurrence"], 1)

    def test_structure_missing_context(self):
        x = np.zeros((16, 7))
        x[6] = np.nan
        self.assertIsNone(structural_evidence(x)[8]["novelty"])

    def test_invalid_grid(self):
        _, g, _ = fixture()
        g["beats"][2] = g["beats"][1]
        with self.assertRaises(ValueError):
            grid_indices(g, 86)

    def test_non_four_beat_bar_excluded(self):
        base, grid, vocal = fixture()
        del grid["downbeats"][3]
        track = prepare(base, grid, vocal)
        self.assertFalse(track["bar_ok"][2])
        self.assertTrue(all(not (i <= 2 < i+4) for i, *_ in windows(track, 4)))

    def test_vocal_gate(self):
        base, _, v = fixture()
        for field, value in (("passed", False), ("snrDb", 19.99), ("step", 0),
                             ("correlation", float("nan")), ("lengthDifferenceMs", 11)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    vocal_evidence({**v, field:value}, base["duration"])

    def test_vocal_coverage(self):
        base, _, v = fixture()
        v["vocalRelative"] = v["vocalRelative"][:5]
        with self.assertRaises(ValueError):
            vocal_evidence(v, base["duration"])

    def test_feature_coverage(self):
        base, grid, vocal = fixture()
        base["features"]["rms"] = [1., 2., 3.]
        with self.assertRaises(ValueError):
            prepare(base, grid, vocal)

    def test_identity_mismatch(self):
        base, grid, vocal = fixture()
        grid["audioId"] = "b"*64
        with self.assertRaises(ValueError):
            prepare(base, grid, vocal)

    def test_duration_ratio_strata_and_baseline(self):
        a = prepare(*fixture())
        b = prepare(*fixture("b"*64, beat_step=.51))
        data = rank(a, b)
        self.assertEqual(set(data), {"4","8","16","32"})
        for bars, group in data.items():
            self.assertGreater(group["eligible"], 0)
            self.assertLessEqual(len(group["top"]), 3)
            self.assertEqual(len(group["baselineTop"]), 1)
            for row in group["top"]:
                self.assertAlmostEqual(row["ratio"], .5/.51)
                self.assertAlmostEqual(row["beatDriftP95Ms"], 0, places=6)
                self.assertAlmostEqual(row["duration"], int(bars)*2)
                self.assertTrue(0 <= row["cost"] <= 1)
            self.assertEqual(group["top"], sorted(group["top"], key=lambda r:r["cost"]))
            self.assertLessEqual(group["baselineTop"][0]["v3CostOnEligibleSet"],
                                 group["top"][0]["v3CostOnEligibleSet"])
        json.dumps(data, allow_nan=False)

    def test_out_of_range_tempo_rejected(self):
        a = prepare(*fixture())
        b = prepare(*fixture("b"*64, beat_step=.65))
        self.assertTrue(all(g["eligible"] == 0 for g in rank(a,b).values()))

    def test_missing_postroll_rejected(self):
        base, grid, vocal = fixture()
        track = prepare(base, grid, vocal)
        track["duration"] = track["times"][-1]
        self.assertTrue(any(i == 36 for i,*_ in windows(track,4)))
        self.assertFalse(any(i == 36 for i,*_ in windows(track,4,incoming=True)))

    def test_duplicate_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/"rows.json"
            p.write_text(json.dumps([{"audioId":"a"},{"audioId":"a"}]))
            with self.assertRaises(ValueError):
                index(p)

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, ga, va = fixture(num_bars=12)
            b, gb, vb = fixture("b"*64, num_bars=12)
            for base in (a,b):
                (root/(base["audioId"]+".json")).write_text(json.dumps(base))
            g, v = root/"grids.json", root/"vocals.json"
            g.write_text(json.dumps([ga,gb]))
            v.write_text(json.dumps([va,vb]))
            output = search(g,v,root,a["audioId"],b["audioId"])
            self.assertGreater(output["candidatesByBars"]["4"]["eligible"], 0)
            self.assertFalse(output["phraseVerified"])
            self.assertFalse(output["productionPromotion"])
            self.assertFalse(output["renderedMetrics"])
            with self.assertRaises(ValueError):
                search(g,v,root,"../bad",b["audioId"])


if __name__ == "__main__":
    unittest.main()
