import json
import tempfile
import unittest
from pathlib import Path

from audio_engine.preview import plan, render


def track(name, spacing=.5):
    return {"audioId": name, "beats": [i * spacing for i in range(65)]}


class PreviewTests(unittest.TestCase):
    def test_directional_cues(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "cues.json"
            candidate = dict(outgoingAudioId="a", incomingAudioId="b",
                             outgoingStart=3, outgoingEnd=11, incomingStart=1,
                             incomingTimeRatio=1)
            data.write_text(json.dumps({"recommendations": [
                dict(status="LISTENER_APPROVED", candidate=candidate, technique="BASS_SWAP")
            ]}))
            self.assertEqual(plan(track("a"), track("b"), data)["suggested"], "BASS_SWAP")
            self.assertFalse(plan(track("b"), track("a"), data)["approved"])

    def test_rejections(self):
        irregular = track("b")
        irregular["beats"][3] += .2
        for other in (track("a"), track("b", .65), irregular, dict(audioId="b", beats=[])):
            with self.assertRaises(ValueError):
                plan(track("a"), other)

    def test_audio(self):
        import numpy as np
        import soundfile as sf
        cue = plan(track("a"), track("b", .49))
        self.assertAlmostEqual(cue["ratio"], .5/.49)
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("a.wav", "b.wav")]
            for path, hz in zip(paths, (90, 330)):
                sf.write(path, .9*np.sin(2*np.pi*hz*np.arange(26*44100)/44100), 44100)
            output = Path(folder) / "preview.wav"
            results = []
            for technique in ("SMOOTH", "BASS_SWAP", "CUT"):
                render(paths, cue, technique, output)
                audio, rate = sf.read(output)
                self.assertEqual(rate, 44100)
                self.assertEqual(audio.shape, (18*44100, 2))
                self.assertLessEqual(np.max(abs(audio)), .961)
                self.assertGreater(np.mean(abs(audio)), .1)
                results.append(audio)
            for i in range(3):
                self.assertFalse(np.array_equal(results[i], results[i-1]))

    def test_equal_tempo_all_serving_techniques(self):
        """Exercise the real renderer without requiring a tempo stretch."""
        import numpy as np
        import soundfile as sf
        cue = plan(track("a"), track("b"))
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("a.wav", "b.wav")]
            for path, hz in zip(paths, (90, 330)):
                sf.write(path, .2*np.sin(2*np.pi*hz*np.arange(26*44100)/44100), 44100)
            output = Path(folder) / "preview.wav"
            for technique in ("SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP"):
                with self.subTest(technique=technique):
                    render(paths, cue, technique, output)
                    audio, rate = sf.read(output)
                    self.assertEqual(rate, 44100)
                    self.assertEqual(audio.shape, (18*44100, 2))
                    self.assertTrue(np.isfinite(audio).all())
                    self.assertLessEqual(np.max(np.abs(audio)), .961)
                    self.assertGreater(np.mean(np.abs(audio)), .01)
