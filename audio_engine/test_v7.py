"""V7 regression tests on generated audio with known faults. No real recordings or model weights."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf
from scipy.fft import next_fast_len

from audio_engine import v7_evidence as ev, v7_measure as ms, v7_structure as st
from audio_engine.preview_dsp import stretch
from audio_engine.v7_render import gains, layout, mix, render_decks
from scripts import v7_benchmark as bench, v7_preference as pref
from scripts.blind_listen import database, session as blind_session, summarize
from scripts.listen_v6 import SR, TAIL, mix_signal

QUIET = lambda *a, **k: None


def clicks(times, seconds, amplitude=.5):
    x = np.zeros(round(seconds*SR), np.float32)
    n = np.arange(2000)
    hit = amplitude*np.exp(-n/250)*np.sin(2*np.pi*1500*n/SR)
    for t in times:
        i = round(t*SR)
        if 0 <= i < len(x)-len(n):
            x[i:i+len(n)] += hit.astype(np.float32)
    return np.stack([x, x], 1)


def song(bpm, bars, seed):
    """Kick, hat, bass and a 1 kHz 'vocal', arranged in eight-bar sections."""
    rng = np.random.default_rng(seed)
    beat = 60/bpm
    seconds = bars*4*beat+6
    t = np.arange(round(seconds*SR))/SR
    section = np.floor(t/(32*beat)).astype(int)
    full = section % 2 == 1
    phase = t % beat
    kick = np.exp(-phase*30)*np.sin(2*np.pi*(55+60*np.exp(-phase*50))*phase)
    hat = rng.normal(size=len(t))*np.exp(-(t % (beat/2))*90)*.15
    bass = np.sin(2*np.pi*(50+seed*3)*t)*(phase > .1)*.25
    voice = np.sin(2*np.pi*1000*t)*(section % 4 == 2)*.2
    x = (kick*np.where(full, .5, .15)+hat*np.where(full, 1, .4)+bass*full+voice).astype(np.float32)*.6
    beats = np.arange(0, bars*4+1)*beat
    return np.stack([x, x], 1), beats


class ToneSeparator:
    """Stands in for Demucs: everything within 900-1100 Hz is 'vocal'."""
    name, revision, device = "test-tone-separator", "fixture", "cpu"

    def __call__(self, audio):
        size = next_fast_len(len(audio), real=True)
        z = np.fft.rfft(audio, size, axis=0)
        f = np.fft.rfftfreq(size, 1/SR)
        parts, taken = {}, np.zeros(len(f), bool)
        for name, lo, hi in (("vocals", 900, 1100), ("bass", 0, 150), ("drums", 5000, SR)):
            m = (f >= lo) & (f < hi)
            taken |= m
            parts[name] = np.fft.irfft(z*m[:, None], size, axis=0)[:len(audio)].astype(np.float32)
        parts["other"] = np.fft.irfft(z*~taken[:, None], size, axis=0)[:len(audio)].astype(np.float32)
        return parts


class GridByLength:
    """Known generated grids, looked up by duration. Not a beat tracker."""
    name, revision, device = "known-grid", "fixture", "cpu"

    def __init__(self, grids):
        self.grids = grids

    def __call__(self, audio, rate=SR):
        beats = self.grids[len(audio)]
        return beats.tolist(), beats[::4].tolist()


def cue(duration=16., bars=8, **extra):
    return dict(dict(startA=10., startB=2., duration=duration, ratio=1., bars=bars), **extra)


def decks(a, b, duration=16., pre=8.):
    """Place two overlap-relative signals on the clip timeline."""
    p, o, total = layout(cue(duration), pre)
    da, db = np.zeros((total, 2), np.float32), np.zeros((total, 2), np.float32)
    da[:p+o], db[p:] = a[:p+o], b[:total-p]
    return da, db


class RenderTests(unittest.TestCase):
    def test_overlap_matches_v6_automation(self):
        rng = np.random.default_rng(1)
        o = 2*SR
        a, b = rng.normal(size=(o, 2)).astype(np.float32), rng.normal(size=(o+5*SR, 2)).astype(np.float32)
        ours = mix(np.vstack([a, np.zeros((5*SR, 2), np.float32)]), b, cue(2.), 0.)[0]
        np.testing.assert_allclose(ours, mix_signal(a, b, o), atol=1e-5)

    def test_contributions_sum_and_gain_shape(self):
        ga, gb = gains(SR, 8*SR, 14*SR)
        self.assertEqual(float(ga[5*SR]), 1)
        self.assertEqual(float(ga[9*SR+10]), 0)
        self.assertEqual(float(gb[SR-1]), 0)
        self.assertEqual(float(gb[2*SR]), 1)

    def test_missing_source_is_refused(self):
        short = lambda path, start, seconds: np.zeros((100, 2), np.float32)
        with self.assertRaises(ValueError):
            render_decks("a", "b", cue(), 8., 60, 60, stretch, short)
        with self.assertRaises(ValueError):
            render_decks("a", "b", cue(startA=2.), 8., 60, 60, stretch, short)


class MeasureTests(unittest.TestCase):
    P, O = 8*SR, 16*SR

    def test_known_lag_and_drift(self):
        beats = np.arange(0, 40, .5)
        a = clicks(beats+.1, 24)
        for lag in (-.030, 0., .020):
            r = ms.alignment_dsp(*decks(a, clicks(beats+.1+lag, 21)), self.P, self.O, 8)
            self.assertEqual(r["status"], "measured")
            self.assertAlmostEqual(r["medianLagMs"], lag*1000, delta=3)
            self.assertAlmostEqual(r["driftMsAcrossOverlap"], 0, delta=3)
        drifting = clicks(beats*(1+.040/16)+.1, 21)
        r = ms.alignment_dsp(*decks(clicks(beats+.1, 24), drifting), self.P, self.O, 8)
        self.assertAlmostEqual(r["driftMsAcrossOverlap"], 40, delta=6)

    def test_no_shared_rhythm_is_not_scored(self):
        rng = np.random.default_rng(3)
        a, b = (np.repeat(rng.normal(size=(n*SR, 1)), 2, 1).astype(np.float32)*.1 for n in (24, 21))
        r = ms.alignment_dsp(*decks(a, b), self.P, self.O, 8)
        self.assertEqual(r["status"], "insufficient_evidence")
        self.assertNotIn("medianLagMs", r)

    def test_model_offsets(self):
        beats = np.arange(0, 24, .5)
        calls = iter([(beats, []), (beats+.015, [])])
        tracker = type("T", (), dict(name="t", revision="r", __call__=lambda s, a: next(calls)))()
        a = b = np.zeros((30*SR, 2), np.float32)
        r = ms.alignment_model(a, b, self.P, self.O, tracker)
        self.assertAlmostEqual(r["medianOffsetMs"], 15, places=3)
        self.assertEqual(ms.alignment_model(a, b, self.P, self.O, None)["status"], "not_measured")

    def test_loudness_reference(self):
        t = np.arange(5*SR)/SR
        x = np.zeros((len(t), 2))
        x[:, 0] = np.sin(2*np.pi*997*t)  # BS.1770: one channel at 0 dBFS reads -3.01
        _, values = ms.windowed_loudness(ms.k_weight(x), .4, .1)
        self.assertAlmostEqual(float(values[20]), -3.01, delta=.05)

    def test_loudness_step(self):
        rng = np.random.default_rng(0)
        x = rng.normal(size=(29*SR, 2)).astype(np.float32)*.05
        x[self.P+self.O:] *= 10**(-12/20)
        loud, energy = ms.loudness_and_energy(x, self.P, self.O, 8)
        self.assertAlmostEqual(loud["beforeAfterDeltaLu"], -12, delta=.5)
        self.assertAlmostEqual(loud["maxOneSecondJumpLu"], 12, delta=1)
        self.assertGreater(energy["maxBarStepLu"], 11)

    def test_bass_collision_and_cancellation(self):
        t = np.arange(29*SR)/SR
        tone = np.repeat(np.sin(2*np.pi*60*t)[:, None], 2, 1)*.2
        zero = np.zeros_like(tone)
        self.assertEqual(ms.bass_collision(tone, zero, self.P, self.O)["collisionFraction"], 0)
        same = ms.bass_collision(tone, tone, self.P, self.O)
        self.assertEqual(same["collisionFraction"], 1)
        self.assertAlmostEqual(same["medianSummationDb"], 3.01, delta=.05)
        self.assertLess(ms.bass_collision(tone, -tone*.9, self.P, self.O)["medianSummationDb"], -15)

    def test_vocal_collision_fraction(self):
        rng = np.random.default_rng(0)
        t = np.arange(29*SR)/SR
        bed = rng.normal(size=(29*SR, 2))*.02
        voice = np.repeat(np.sin(2*np.pi*1000*t)[:, None], 2, 1)*.2
        a = (bed+voice).astype(np.float32)
        b = (bed+voice*((t >= 8) & (t < 12))[:, None]).astype(np.float32)  # first 4 of 16 seconds
        a[self.P+self.O:] = 0
        b[:self.P] = 0
        args = (a, b, a, b, self.P, self.O)
        r = ms.vocal_collision(*args, ToneSeparator())
        self.assertEqual(r["basis"], "rendered_audio_stem_model")
        self.assertAlmostEqual(r["collisionFraction"], .25, delta=.03)
        self.assertEqual(ms.vocal_collision(*args, None)["status"], "not_measured")

        class Broken(ToneSeparator):
            def __call__(self, audio):
                return {k: v*.5 for k, v in super().__call__(audio).items()}
        self.assertEqual(ms.vocal_collision(*args, Broken())["status"], "insufficient_evidence")

    def test_click_and_clipping(self):
        rng = np.random.default_rng(0)
        t = np.arange(29*SR)/SR
        x = np.repeat((np.sin(2*np.pi*200*t)*.1+rng.normal(size=len(t))*.0005)[:, None], 2, 1)
        self.assertFalse(ms.discontinuity(x, self.P, self.O)["clickSuspected"])
        x[self.P] += .5
        r = ms.discontinuity(x, self.P, self.O)
        self.assertTrue(r["joins"]["entry"]["clickSuspected"])
        self.assertFalse(r["joins"]["exit"]["clickSuspected"])
        c = ms.clipping(np.full((SR, 2), 1.2, np.float32), .1)
        self.assertEqual(c["overFullScaleSamples"], 2*SR)
        self.assertGreater(c["summedSamplePeakDbfs"], 0)
        self.assertLess(c["deliveredTruePeakDbtp"], 0)

    def test_v7_choice_ignores_missing_and_rejects_clicks(self):
        def row(bass, click=False, vocal=None):
            group = lambda **k: dict(status="measured", **k)
            return dict(beatAlignment=group(p95AbsLagMs=5.), beatAlignmentModel=dict(status="not_measured"),
                        vocalCollision=dict(status="not_measured") if vocal is None else group(collisionFraction=vocal),
                        bassCollision=group(collisionFraction=bass), loudnessContinuity=group(maxOneSecondJumpLu=2.),
                        energyContinuity=group(maxBarStepLu=1.), discontinuity=group(worstPercentile=.5, clickSuspected=click))
        r = ms.choose_v7([("a", row(.4)), ("b", row(.1, vocal=1.)), ("c", row(0, click=True))])
        self.assertEqual((r["clip"], r["usable"]), ("b", 2))
        self.assertNotIn("vocalCollision", r["metrics"])
        self.assertIsNone(ms.choose_v7([("c", row(0, click=True))]))


class StructureTests(unittest.TestCase):
    def fixture(self, passed=True):
        from audio_engine.test_cue_search_v6 import BANDS
        bars, bar = 40, 2.
        duration = bars*bar+6
        t = np.arange(round(duration/.1))*.1
        section = (t//(8*bar)).astype(int)
        full = np.isin(section, (1, 3)).astype(float)
        onset = .3+full
        ramp = section == 2
        onset = np.where(ramp, .3+.6*((t % (8*bar))/(8*bar)), onset)
        base = dict(audioId="a"*64, duration=duration,
                    features=dict(frameStepSeconds=.1, rms=(.05+.3*full).tolist(), onsetStrength=onset.tolist(),
                                  # A build brightens as well as gaining onsets.
                                  frequencyBands={k: (.1+.3*full+(.2*ramp*(t % 16)/16 if "igh" in k else 0)).tolist()
                                                  for k in BANDS}))
        grid = dict(audioId="a"*64, beats=(np.arange(bars*4+1)*.5).tolist(), downbeats=(np.arange(bars+1)*bar).tolist())
        stems = dict(audioId="a"*64, passed=passed, step=.1, snrDb=25., correlation=.999, lengthDifferenceMs=0.,
                     vocalRelative=np.isin(section, (3,)).astype(float).tolist(),
                     bassRelative=(.02+.5*full).tolist(), drumsRelative=(.02+.5*full).tolist())
        return base, grid, stems

    def test_known_arrangement(self):
        r = st.analyze(*self.fixture())
        at = lambda kind: [e["bar"] for e in r["events"] if e["type"] == kind]
        self.assertEqual(at("boundary"), [8, 16, 24, 32])
        self.assertEqual(at("drop"), [8, 24])
        self.assertIn(16, at("build"))
        self.assertEqual(at("vocal_entrance"), [24])
        self.assertEqual(at("vocal_exit"), [32])
        self.assertEqual(at("breakdown"), [0, 16, 32])
        self.assertEqual(r["phraseGrid"]["phaseBar"], 0)
        self.assertFalse(r["phraseGrid"]["ambiguous"])
        groups = [s["group"] for s in r["sections"]]
        self.assertEqual(groups[1], groups[3])
        self.assertTrue(r["sections"][1]["recurring"])
        for e in r["events"]:
            self.assertEqual((e["provenance"], e["verified"], e["scoreCalibrated"]), ("prediction", False, False))

    def test_failed_stems_make_no_vocal_claim(self):
        r = st.analyze(*self.fixture(passed=False))
        self.assertFalse(r["stemsUsed"])
        self.assertFalse([e for e in r["events"] if e["type"].startswith("vocal")])

    def test_annotations_stay_separate(self):
        r = st.analyze(*self.fixture())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"a.json"
            data = dict(audioId="a"*64, annotator="listener", events=[dict(type="drop", seconds=16.2), dict(type="drop", seconds=70.)])
            path.write_text(json.dumps(data))
            score = st.evaluate(r, st.load_annotations(path, "a"*64))["events"]["drop"]
            self.assertEqual((score["matched"], score["precision"], score["recall"]), (1, .5, .5))
            path.write_text(json.dumps({**data, "annotator": ""}))
            with self.assertRaises(ValueError):
                st.load_annotations(path, "a"*64)


class PipelineTests(unittest.TestCase):
    """Generated library through the real analyzer, Rubber Band and session server format."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        library = cls.root/"library"
        (library/"nested").mkdir(parents=True)
        grids = {}
        for i, bpm in enumerate((120, 121, 122, 123, 124, 125, 126)):
            audio, beats = song(bpm, 32, i+1)
            path = library/("nested" if i % 2 else ".")/f"Artist {i} - Song {i}.wav"
            sf.write(path, audio, SR, subtype="PCM_16")
            grids[len(audio)] = beats
        (library/"copy.wav").write_bytes((library/"Artist 0 - Song 0.wav").read_bytes())
        (library/"broken.mp3").write_bytes(b"not audio")
        env = dict(MIXLAB_AUDIO_INPUT=str(library), MIXLAB_AUDIO_ANALYSIS=str(cls.root/"analysis"),
                   MIXLAB_V7_STATE=str(cls.root/"v7"))
        patcher = patch.dict(os.environ, env)
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.tracker, cls.separator = GridByLength(grids), ToneSeparator()
        cls.before = ev.process(ev.discover(library, cls.root/"v7"), cls.root/"analysis", cls.root/"v7", cls.tracker, None, QUIET)
        subprocess.run([sys.executable, "-m", "audio_engine.analyze"], capture_output=True)  # exits 1 on broken.mp3
        cls.first = cls.process()
        cls.run_dir = cls.root/"v7/runs/test"
        cls.planned = bench.plan(cls.run_dir, 6, (8, 16), 5, log=QUIET)
        cls.rendered = bench.render(cls.run_dir, log=QUIET)
        cls.measured = bench.measure(cls.run_dir, None, cls.separator, log=QUIET)

    @classmethod
    def process(cls):
        return ev.process(ev.discover(ev.input_root(), ev.state_root()), ev.analysis_root(), ev.state_root(),
                          cls.tracker, cls.separator, QUIET)

    def test_discovery_and_stage_caches(self):
        self.assertEqual(self.before["discovered"], 8)  # the duplicate file collapses
        self.assertEqual(len(self.before["awaitingBaseAnalysis"]), 8)
        self.assertEqual([f["file"] for f in self.first["failed"]], ["broken.mp3"])
        self.assertEqual(self.first["beats"], dict(cached=7, computed=0))
        self.assertEqual(self.first["stems"], dict(cached=0, computed=7, gateFailed=0))
        self.assertEqual(self.process()["stems"], dict(cached=7, computed=0, gateFailed=0))

    def test_plan_render_measure(self):
        self.assertEqual(self.planned["recordings"], 7)
        self.assertEqual(self.planned["pairs"], 6)
        self.assertGreater(self.planned["clips"], 8)
        self.assertEqual(self.rendered, dict(rendered=self.planned["clips"], existing=0, failed=0))
        self.assertEqual(self.measured, dict(measured=self.planned["clips"], existing=0, missing=0, failed=0))
        self.assertEqual(bench.render(self.run_dir, log=QUIET)["existing"], self.planned["clips"])
        self.assertEqual(bench.measure(self.run_dir, None, self.separator, log=QUIET)["existing"], self.planned["clips"])
        self.assertFalse(list((self.run_dir/"audio").glob("*-a.flac")))

    def test_real_rubber_band_render_is_aligned(self):
        data, metrics = bench.load_run(self.run_dir)
        rows = [m["beatAlignment"] for m in metrics.values()]
        good = [r["p95AbsLagMs"] for r in rows if r["status"] == "measured"]
        self.assertGreater(len(good), len(rows)*.5)
        self.assertLess(float(np.median(good)), 12)

    def test_split_holds_out_recordings(self):
        plan = json.loads((self.run_dir/"plan.json").read_text())
        for t in plan["trials"]:
            sides = {plan["split"][t["a"]], plan["split"][t["b"]]}
            self.assertEqual(t["split"], sides.pop() if len(sides) == 1 else "cross")
        self.assertEqual(sorted(plan["split"].values()).count("validation"), 2)

    def test_report_is_complete_and_unpromoted(self):
        r = bench.report(self.run_dir)
        self.assertEqual(r["clipsMeasured"], self.planned["clips"])
        self.assertEqual(r["v6MinusV3"]["alignmentModelMs"]["pairs"], 0)
        self.assertGreater(r["v6MinusV3"]["alignmentModelMs"]["unavailableTrials"], 0)
        self.assertIsNone(r["v6MinusV3"]["alignmentModelMs"]["meanDelta"])
        self.assertGreater(r["v6MinusV3"]["bassCollision"]["pairs"], 0)
        self.assertFalse(r["productionPromotion"])
        self.assertNotIn("Delta", json.dumps(bench.brief(r)))

    def test_blind_session_and_results(self):
        root = bench.state_root()/"sessions/s1"
        split = max(("development", "cross"), key=lambda s: sum(
            t["split"] == s and t["arms"].get("v3") != t["arms"].get("v6") for t in bench.load_run(self.run_dir)[0]["trials"]))
        made = bench.make_session(self.run_dir, root, ("v3", "v6"), 3, split, 1, 11)
        self.assertEqual(made["trials"], made["distinct"]+1)
        public = (root/"blind-trials.json").read_text()
        for secret in ("v3", "v6", "baseline", "challenger", "repeat", "bars"):
            self.assertNotIn(secret, public)
        key, trials = blind_session(root.resolve())
        private = json.loads((root/"private-results.json").read_text())["rows"]
        self.assertEqual(private[-1]["repeatOf"] is not None, True)
        clips = [trials[private[-1]["repeatOf"]]["clips"], trials[-1]["clips"]]
        role = lambda i, c: next(k for k, v in private[i]["arms"].items() if v["clip"] == c)
        self.assertNotEqual(role(private[-1]["repeatOf"], clips[0][0]), role(len(trials)-1, clips[1][0]))
        for i, t in enumerate(trials):
            with closing(database(root)) as db, db:
                want = private[i]["arms"]["challenger"]["clip"]
                db.execute("INSERT INTO votes VALUES (?,?,?)", (key, t["id"], "AB"[t["clips"].index(want)]))
            if i < len(trials)-1:
                for early in (bench.results(root), summarize(root)):
                    self.assertEqual(early["status"], "incomplete")
                    self.assertNotIn("counts", early)
        r = bench.results(root)
        self.assertEqual(r["counts"]["challenger"], made["distinct"])
        self.assertEqual(r["repeatAgreement"], dict(same=1, total=1))
        rows, skipped = pref.load([root, root])
        self.assertEqual((len(rows), skipped), (made["distinct"], []))
        if split == "development":
            self.assertEqual(pref.learn(rows)["status"], "insufficient_development_feedback")
        with self.assertRaises(FileExistsError):
            bench.make_session(self.run_dir, root, ("v3", "v6"), 3, split, 1, 11)


class PreferenceTests(unittest.TestCase):
    def rows(self, n, prefix, split, rng, signal=True):
        out = []
        for i in range(n):
            x = rng.normal(size=len(pref.FEATURES))
            x[1] = np.nan  # Beat This! unavailable
            y = float(rng.random() < 1/(1+np.exp(3*x[3]))) if signal else float(rng.random() < .5)
            out.append(dict(recordings={f"{prefix}{i%12}a", f"{prefix}{i%12}b"}, split=split, x=x, y=y))
        return out

    def test_learns_known_signal_and_validates(self):
        rng = np.random.default_rng(0)
        r = pref.learn(self.rows(80, "d", "development", rng)+self.rows(40, "v", "validation", rng))
        self.assertEqual(r["status"], "validated_once_exploratory")
        self.assertTrue(r["beatsBaselines"])
        self.assertLess(r["weights"]["bassCollision"], 0)
        self.assertIn("alignmentModelMs", r["droppedFeatures"])
        self.assertFalse(r["productionPromotion"])

    def test_noise_does_not_beat_baselines(self):
        rng = np.random.default_rng(1)
        r = pref.learn(self.rows(60, "d", "development", rng, False)+self.rows(200, "v", "validation", rng, False))
        self.assertFalse(r["beatsBaselines"])

    def test_leakage_and_small_samples_refused(self):
        rng = np.random.default_rng(2)
        with self.assertRaises(ValueError):
            pref.learn(self.rows(40, "d", "development", rng)+self.rows(12, "d", "validation", rng))
        self.assertEqual(pref.learn(self.rows(5, "d", "development", rng))["status"], "insufficient_development_feedback")


if __name__ == "__main__":
    unittest.main()
