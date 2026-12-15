"""Fit only on saved numeric song-fit judgments. Runtime scoring needs no ML libraries."""
import json
from functools import lru_cache
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = HERE/'benchmarks/taste_v1.json'
FEATURES = ('Rhythm','Tone','Texture','Level','Tempo','CLAP','EffNet')
MIN_RATINGS = 10


def fit(rows):
    import numpy as np
    if len(rows) < MIN_RATINGS:
        return None
    x = np.array([[row['features'][k] for k in FEATURES] for row in rows])
    y = np.array([row['rating'] for row in rows])
    center = x.mean(axis=0)
    scale = np.maximum(.1,x.std(axis=0))
    z = (x-center)/scale
    slopes = np.linalg.solve(z.T@z + 20*np.eye(len(FEATURES)), z.T@(y-y.mean()))/scale
    return dict(count=len(rows), mean=float(y.mean()), center=dict(zip(FEATURES,center.tolist())),
                slopes=dict(zip(FEATURES,slopes.tolist())))


def predict(model, features, classic):
    estimate = model['mean'] + sum((features[k]-model['center'][k])*model['slopes'][k] for k in FEATURES)
    # Reserve half the score for Classic until we have more independent judgments.
    return .5*classic + .5*max(1., min(5., estimate))/5


@lru_cache(maxsize=2)
def load_model(modified):
    return json.loads(MODEL.read_text())


def current():
    return load_model(MODEL.stat().st_mtime_ns) if MODEL.is_file() else None


def examples():
    from .compatibility import compare, model_scores, WEIGHTS, INDEX, pair_key
    records = {}
    for path in sorted((HERE/'benchmarks').glob('song_fit_*.json')):
        for clip in json.loads(path.read_text()):
            if clip.get('status') != 'LISTENER_REVIEWED' or clip.get('songFitRating') not in range(1,6):
                continue
            a,b = (clip[k+'AudioId'] for k in ('outgoing','incoming'))
            tracks = [json.loads((INDEX.parent/'analysis'/f'{key}.json').read_text()) for key in (a,b)]
            features = compare(*tracks,clip['cue'])
            features.update(model_scores(a,b))
            if not all(k in features for k in FEATURES):
                raise ValueError('Index both recordings before fitting')
            base = sum(w*features[k] for k,w in WEIGHTS.items())
            records[pair_key(a,b)] = dict(a=a,b=b,features=features,classic=base,
                                           rating=clip['songFitRating'])
    return list(records.values())


def disjoint(rows, excluded):
    return [x for x in rows if x['a'] not in excluded and x['b'] not in excluded]


def evaluate(rows):
    # Compare two choices for one starting track using the same fitted model.
    # No recording from either example can appear in that fit.
    tests = []
    for left,right in combinations(rows,2):
        if left['a'] != right['a'] or left['rating'] == right['rating']:
            continue
        train = disjoint(rows,{left['a'],left['b'],right['b']})
        model = fit(train)
        if not model:
            continue
        high,low = sorted((left,right),key=lambda x:-x['rating'])
        tests.append(dict(seed=left['a'],preferred=high['b'],other=low['b'],train=len(train),
                          classic=[round(100*r['classic']) for r in (high,low)],
                          personal=[round(100*predict(model,r['features'],r['classic'])) for r in (high,low)]))
    summary = {}
    for name in ('classic','personal'):
        margins = [t[name][0]-t[name][1] for t in tests]
        summary[name] = dict(wins=sum(x>0 for x in margins), ties=margins.count(0),
                             losses=sum(x<0 for x in margins))
    return dict(summary=summary,seeds=len({t['seed'] for t in tests}),comparisons=tests)


if __name__ == '__main__':
    rows = examples()
    model = fit(rows)
    if not model:
        raise SystemExit('Not enough ratings')
    report = evaluate(rows)
    for path, data in [(MODEL,model),(MODEL.with_name('taste_validation.json'),report)]:
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(data,indent=2)+'\n')
        temp.replace(path)
    print(model,report['summary'],report['seeds'])
