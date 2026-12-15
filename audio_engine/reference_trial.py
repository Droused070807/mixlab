"""Offline comparison. Run from the project root with the audio environment."""
import json
import math
from itertools import combinations
from statistics import mean
from pathlib import Path

from . import taste
from .compatibility import compare, model_scores, pair_key, preferences, WEIGHTS
from .preview import plan

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent/'research/audio'
BENCH = HERE/'benchmarks'
# Local DuckDB snapshot, original releases only. BPM, Camelot, energy, danceability.
CATALOG = {
    'Where You Are': (126,'8A',.832,.560),
    'Beauty and a Beat': (128,'8B',.843,.602),
    "Club Can't Handle Me": (127.97,'8B',.869,.616),
    'On the Floor': (130,'2A',.777,.730),
    'Memories': (129.98,'4B',.916,.546),
    'Close to Me': (144.08,'12A',.750,.572),
    'Sexy and I Know It': (130.02,'9B',.861,.707),
    'Shots': (128.02,'3B',.856,.825),
    "Don't Stop the Music": (122.67,'11A',.669,.835)
}


def audit():
    rows = []
    for a,b in json.loads((BENCH/'reference_pairs.json').read_text()):
        x,y = [CATALOG.get(s.split(' — ')[0]) for s in (a,b)]
        row = dict(outgoing=a,incoming=b)
        if x and y:
            gap = abs(int(x[1][:-1])-int(y[1][:-1]))
            harmonic = gap == 0 or (gap in (1,11) and x[1][-1]==y[1][-1])
            row.update(keyAllowed=harmonic, tempoGap=abs(y[0]/x[0]-1),
                       energyGap=abs(y[2]-x[2]), danceGap=abs(y[3]-x[3]))
        rows.append(row)
    return rows


def score(f, reference, tolerance):
    # Compare the amount of stylistic change to the approved mix. No genre labels.
    style = 1-mean(abs(f[k]-reference[k]) for k in ('CLAP','EffNet'))
    # The catalog tempo range has a one percentage point allowance for grid error.
    tempo = max(0, 1-(1-f['Tempo'])*.08/tolerance)
    continuity = .55*f['Level']+.45*f['Texture']
    return .36*f['Rhythm']+.23*continuity+.18*style+.13*tempo+.10*f['Tone']


def features(a,b,cue):
    return {**compare(a,b,cue), **model_scores(a['audioId'],b['audioId'])}


def evaluate(rows, ref, tol, excluded):
    groups = {}
    for a,b in combinations(taste.disjoint(rows,excluded),2):
        if a['a']!=b['a'] or a['rating']==b['rating']:
            continue
        high,low = sorted((a,b),key=lambda r:-r['rating'])
        model = taste.fit(taste.disjoint(rows,{a['a'],a['b'],b['b']}))
        if not model:
            continue
        group = groups.setdefault(a['a'],dict(classic=[],personal=[],trial=[]))
        for key,fn in [('classic',lambda r:r['classic']),
                       ('personal',lambda r:taste.predict(model,r['features'],r['classic'])),
                       ('trial',lambda r:score(r['features'],ref,tol))]:
            margin = fn(high)-fn(low)
            group[key].append(.5 if abs(margin)<1e-9 else int(margin>0))
    return {k:dict(points=sum(sum(g[k]) for g in groups.values()),
                   comparisons=sum(len(g[k]) for g in groups.values()),
                   seedMean=mean(mean(g[k]) for g in groups.values())) for k in next(iter(groups.values()))}


def run():
    tracks = {p.stem:json.loads(p.read_text()) for p in (AUDIO/'analysis').glob('*.json')}
    bench = json.loads((BENCH/'overlap_v1.json').read_text())['clips'][0]
    a,b = [tracks[bench[k+'AudioId']] for k in ('outgoing','incoming')]
    ref = features(a,b,plan(a,b))
    rows = audit()
    tol = max(r['tempoGap'] for r in rows if 'tempoGap' in r)+.01
    rated = taste.examples()
    report = dict(references=rows,benchmarkFeatures=ref,tempoLimit=tol,
                  ratings=len(rated),results=evaluate(rated,ref,tol,{a['audioId'],b['audioId']}))
    print(report['results'],tol,flush=True)
    sources = {s['sha256'] for s in json.loads((HERE/'library_sources.json').read_text())}
    past = set(preferences()) | {pair_key(c['outgoingAudioId'],c['incomingAudioId'])
                  for c in json.loads((BENCH/'overlap_v1.json').read_text())['clips']}
    picks = []
    for start in sorted({r['a'] for r in rated}):
        pool = []
        for end in sorted(sources):
            if end not in tracks or pair_key(start,end) in past:
                continue
            try:
                cue = plan(tracks[start],tracks[end])
                if abs(cue['ratio']-1)>tol or cue['approved']:
                    continue
                f = features(tracks[start],tracks[end],cue)
            except ValueError:
                continue
            if not all(k in f for k in taste.FEATURES):
                continue
            pool.append(dict(outgoingAudioId=start,incomingAudioId=end,cue=cue,
                             classic=sum(w*f[k] for k,w in WEIGHTS.items()),
                             trial=score(f,ref,tol),features=f))
        if not pool:
            continue
        for method in ('classic','trial'):
            best=max(pool,key=lambda p:p[method])
            best.setdefault('picks',[]).append(method)
            if best not in picks:
                picks.append(best)
    report['picks']=picks
    (BENCH/'reference_trial.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    for p in picks:
        print(p['outgoingAudioId'][:8],p['picks'],round(p['classic'],2),round(p['trial'],2),tracks[p['incomingAudioId']]['filename'][:34])


if __name__=='__main__':
    run()
