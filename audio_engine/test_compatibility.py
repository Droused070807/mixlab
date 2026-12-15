import json
from unittest import TestCase
from unittest.mock import patch

from audio_engine.compatibility import BENCHMARK, pair_key, preferences, rank
from audio_engine.preview import plan


def recording(key, spacing=.5):
    return dict(audioId=key, tempo={"spanBpm":60/spacing},
                beats=[i*spacing for i in range(81)],
                pitch={"chromaMean":[1,0,0]*4},
                features={"frameStepSeconds":.05, "rms":[.1]*1000,
                          "onsetStrength":([1]+[0]*9)*100,
                          "frequencyBands":{k:[.2]*1000 for k in
                              ("bass","lowMid","mid","highMid","high")}})


class MatchTests(TestCase):
    def test_benchmark(self):
        clips = json.loads(BENCHMARK.read_text())["clips"]
        ratings = json.loads(BENCHMARK.with_name("song_fit_01.json").read_text())
        for clip, expected in zip(ratings, ["avoid"]*4 + ["neutral"], strict=True):
            key = pair_key(clip["incomingAudioId"], clip["outgoingAudioId"])
            self.assertEqual(preferences()[key], expected)
        for c in clips[3:5]:
            self.assertEqual(preferences()[pair_key(c["incomingAudioId"],c["outgoingAudioId"])], "avoid")
        cue = plan(*[recording(clips[0][k+"AudioId"]) for k in ("outgoing","incoming")])
        self.assertEqual(cue["suggested"], "HP_CENTER_OVERLAP")
        self.assertEqual(cue["duration"], 7.38)

    def test_feedback_and_tempo(self):
        a, b, c = map(recording,"abc")
        tracks = [a, b, c, recording("d", .75)]
        rows = rank(a, tracks, {"a:b":"avoid", "a:d":"like"})
        self.assertEqual([r["audioId"] for r in rows if r["eligible"]], ["c"])
        self.assertLess(rows[0]["adjustment"], 0)
        self.assertEqual(rank(a, tracks, {"a:c":"like"})[0]["audioId"], "c")
        self.assertFalse(rank(b, [a], {"a:b":"avoid"})[0]["eligible"])

    def test_no_forced_match(self):
        with patch("audio_engine.compatibility.compare", return_value={"Rhythm":.2,"Tone":.1,"Level":.2,"Tempo":1,"Texture":.2}):
            self.assertFalse(rank(recording("a"), [recording("b")], {})[0]["eligible"])

    def test_hybrid_and_classic(self):
        a, b = recording('a'), recording('b')
        with patch('audio_engine.compatibility.model_scores', return_value={'CLAP': .4, 'EffNet': .2}):
            row = rank(a, [b], {}, 'hybrid')[0]
            self.assertEqual(row['score'], 56)
            self.assertFalse(row['eligible'])
            self.assertEqual(row['engine'], 'hybrid')
            self.assertEqual(rank(a, [b], {}, 'classic')[0]['score'], 100)
            self.assertFalse(rank(a, [b], {'a:b':'avoid'})[0]['eligible'])
            self.assertNotIn('score', rank(a, [recording('c',.75)], {})[0])

    def test_incomplete_cache(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, patch('audio_engine.compatibility.INDEX', Path(tmp)):
            for folder, size in [('clap',512),('discogs-effnet-bs1-1',1280)]:
                dest = Path(tmp)/folder
                dest.mkdir()
                for name in ('a','b'):
                    (dest/(name+'.json')).write_text(json.dumps([1]+[0]*(size-1)))
            self.assertEqual(rank(recording('a'),[recording('b')],{},'hybrid')[0]['engine'], 'hybrid')
            (dest/'a.json').write_text('[]')
            self.assertEqual(rank(recording('a'),[recording('b')],{},'hybrid')[0]['engine'], 'classic')

    def test_two_stage_selection(self):
        def discovery(a, b):
            return {"CLAP": 1 - int(b)/10, "EffNet": .5}
        def dj(a, b, cue):
            score = .65 + int(b['audioId'])*.03
            return dict(Rhythm=score, Tone=score, Texture=score, Level=score, Tempo=score)
        tracks = [recording(str(i)) for i in range(9)]
        with patch('audio_engine.compatibility.model_scores', side_effect=discovery), patch(
                'audio_engine.compatibility.compare', side_effect=dj) as compare:
            rows = rank(recording('a'), tracks, {}, 'two_stage')
            self.assertEqual(compare.call_count, 6)
            self.assertEqual(rows[0]['audioId'], '5')
            self.assertEqual(rows[0]['discoveryRank'], 6)
            self.assertEqual(rows[0]['engine'], 'two_stage')
            rows = rank(recording('a'), tracks, {'0:a':'avoid','8:a':'like'}, 'two_stage')
            self.assertEqual(rows[0]['audioId'], '8')
            self.assertFalse(next(x for x in rows if x['audioId']=='0')['eligible'])
            self.assertEqual(sum(r.get('discoveryRank') == 1 for r in rows),1)

    def test_two_stage_fallback_and_history(self):
        a, b, c = map(recording,'abc')
        rows = rank(a, [b], {'a:c':'like'}, 'two_stage', history=[c])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['engine'],'classic')
        self.assertGreater(rows[0]['adjustment'],0)
        with patch('audio_engine.compatibility.model_scores',return_value={'CLAP':1,'EffNet':1}):
            row = rank(a, [recording('b', .75)], {'a:b':'like'}, 'two_stage')[0]
            self.assertFalse(row['eligible'])
