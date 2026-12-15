"""Offline, frozen-model similarity test. No training or ranking overrides."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

from .embeddings import tensorflow_encoder, torch_encoder, unit

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / 'audio_engine/benchmarks'
AUDIO = ROOT / 'research/audio'
MODELS = Path(os.environ.get('MIXLAB_MODELS', '/tmp/mixlab-models'))
NUMERIC = json.loads((BENCH/'song_fit_01.json').read_text())
EARLIER = json.loads((BENCH/'overlap_v1.json').read_text())['clips']
PAIRS = NUMERIC + [EARLIER[i] for i in (0, 3, 4)]


def run(name):
    sr, encode = tensorflow_encoder(name, MODELS) if name.endswith('-1') else torch_encoder(name, MODELS)
    cache = {}
    def features(clip, side):
        key = clip[side+'AudioId']
        path = AUDIO/'input'/clip[side]
        if key not in cache:
            assert hashlib.sha256(path.read_bytes()).hexdigest() == key
            raw = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-ar',str(sr),'-ac','1','-f','f32le','-'])
            samples = np.frombuffer(raw, dtype='<f4').copy()
            def segment(mid):
                start = max(0,min(len(samples)-10*sr,round(mid-5*sr)))
                return unit(encode(samples[start:start+10*sr]))
            track = unit(np.mean([segment(len(samples)*t) for t in (.25,.5,.75)], axis=0))
            cache[key] = track,segment
        track,segment = cache[key]
        if 'cue' in clip:
            c = clip['cue']
            mid = c['startA'] + c['duration']/2 if side=='outgoing' else c['startB']+c['duration']/c['ratio']/2
        else:
            mid = (clip[side+'Start']+clip[side+'End'])/2
        return track, segment(mid*sr)
    scores = []
    for pair in PAIRS:
        a,b = (features(pair,side) for side in ('outgoing','incoming'))
        scores.append([float(x@y) for x,y in zip(a,b)])
        print(name,pair['file'],scores[-1],flush=True)
    (MODELS/(name+'.scores.json')).write_text(json.dumps(scores))



def summarize():
    results = {'pairs': [dict(file=c['file'], outgoing=c['outgoing'], incoming=c['incoming'],
                              songFitRating=c.get('songFitRating')) for c in PAIRS],
               'comparisons': {}}
    def measure(scores):
        good = [i for i, c in enumerate(NUMERIC) if c['songFitRating'] == 3]
        bad = [i for i, c in enumerate(NUMERIC) if c['songFitRating'] == 2]
        assert good == [4] and bad == list(range(4))
        deltas = [scores[4]-scores[i] for i in bad]
        result = dict(scores=scores, wins=sum(d>0 for d in deltas),
                      ties=sum(d==0 for d in deltas), gapToBestLowerRated=min(deltas))
        if len(scores) == 8:
            result['referenceAboveDisliked'] = sum(scores[5] > x for x in scores[6:])
        return result
    results['comparisons']['originalMixLab'] = measure([c['ranking']['score'] for c in NUMERIC])
    for name in ('discogs-effnet-bs1-1', 'msd-musicnn-1', 'mert', 'clap'):
        data = json.loads((MODELS/(name+'.scores.json')).read_text())
        assert np.shape(data) == (8,2) and np.isfinite(data).all()
        for i, mode in enumerate(('track', 'cue')):
            results['comparisons'][name+'-'+mode] = measure([row[i] for row in data])
    (BENCH/'pretrained_results.json').write_text(json.dumps(results, indent=2, ensure_ascii=False)+'\n')
    for k, v in results['comparisons'].items():
        print(k, v['wins'], v['ties'], v.get('referenceAboveDisliked'), round(v['gapToBestLowerRated'],4))


if __name__ == '__main__':
    if sys.argv[1] == 'summarize':
        summarize()
    else:
        run(sys.argv[1])
