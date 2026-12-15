"""Compare four rankers on the same seeds and fresh catalog, with a private key."""
from pathlib import Path
import hashlib
import html
import json
import secrets
import sys

import numpy as np
import soundfile as sf

from .compatibility import rank, model_scores, preferences, pair_key
from .preview import plan, render

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent / 'research/audio'



def main(number=2):
    if number not in (2, 3, 4, 5):
        raise ValueError("Expected round 2 through 5")
    folder = AUDIO/'benchmarks'/f'blind_{number:02}'
    seeds = ['548cf1ef', '90680142', '3454180e']
    if number >= 3:
        seeds.append('1f1ed444')
    if number == 4:
        seeds.extend(['0f73c976', 'f45f9f71'])
    past = preferences()
    if (folder/'key.json').exists():
        raise FileExistsError('Round already has a key. Keep existing ratings intact.')
    tracks = {p.stem: json.loads(p.read_text()) for p in (AUDIO/'analysis').glob('*.json')}
    sources = {c['sha256']:c for c in json.loads((HERE/'library_sources.json').read_text())}
    public = folder/'listen'
    public.mkdir(parents=True,exist_ok=True)
    selections = []
    passes = []
    technique = 'SMOOTH'
    if number == 5:
        report = json.loads((HERE/'benchmarks/reference_trial.json').read_text())
        # Only disagreements give a head-to-head result.
        selections = [p for p in report['picks'] if len(p['picks']) == 1]
        technique = 'HP_CENTER_OVERLAP'
        seeds = []
    for prefix in seeds:
        seed = next(v for k,v in tracks.items() if k.startswith(prefix))
        candidates = []
        for key, source in sources.items():
            if (source.get("batch") == "expansion") != (number == 4):
                continue
            if number >= 3 and pair_key(seed['audioId'], key) in past:
                continue
            try:
                cue = plan(seed, tracks[key])
            except ValueError:
                continue
            if abs(1-cue['ratio']) <= .05:
                candidates.append(tracks[key])
        history = [t for k,t in tracks.items() if pair_key(seed['audioId'], k) in past] if number >= 3 else []
        def results(mode):
            return rank(seed, candidates, {}, mode, history=history)
        methods = [('Classic',results('classic'))]
        if number == 4:
            methods.append(('Personalized',results('personal')))
        else:
            hybrid = results('hybrid')
            methods.append(('Hybrid',hybrid))
            if number == 3:
                methods.append(('Two-stage',results('two_stage')))
            else:
                methods.extend([('CLAP',hybrid), ('EffNet',hybrid)])
        picks = {}
        for mode, rows in methods:
            playable = [r for r in rows if r.get('scores') and r['vote'] != 'avoid']
            if mode not in ('CLAP','EffNet'):
                best = next((r for r in playable if r["eligible"]), None)
                if best is None and number == 4:
                    passes.append(dict(seed=seed['audioId'], mode=mode, poolSize=len(candidates)))
                    continue
                if best is None:
                    raise ValueError(f"No eligible {mode} match for {prefix}")
            else:
                best = max(playable,key=lambda r:model_scores(seed['audioId'],r['audioId'])[mode])
            picks.setdefault(best['audioId'],[]).append(mode)
        for key, winners in picks.items():
            selections.append(dict(outgoingAudioId=seed['audioId'], incomingAudioId=key,
                                   picks=winners, cue=plan(seed,tracks[key]), poolSize=len(candidates)))
    if not selections:
        raise ValueError("No matches cleared the thresholds")
    secrets.SystemRandom().shuffle(selections)
    for index, row in enumerate(selections,1):
        paths = []
        for side in ('outgoing','incoming'):
            key = row[side+'AudioId']
            row[side] = tracks[key]['filename']
            source = AUDIO/'input'/row[side]
            assert hashlib.sha256(source.read_bytes()).hexdigest() == key
            paths.append(source)
        dest = public/f'{index:02}.wav'
        render(paths,row['cue'],technique,dest)
        x,sr = sf.read(dest)
        assert sr == 44100 and x.shape[1] == 2 and .01 < abs(x).max() < .961
        assert min(np.std(section) for section in np.array_split(x,5)) > .001
        row.update(file=dest.name, sha256=hashlib.sha256(dest.read_bytes()).hexdigest(), status='UNRATED')
        print(index,'verified',flush=True)
    (folder/'key.json').write_text(json.dumps(dict(technique=technique,clips=selections,passes=passes),indent=2))
    credits = ['<meta charset="utf-8"><title>Recording credits</title><h1>Recording credits</h1>',
               '<p>New recordings in the MixLab library. Listening excerpts are trimmed, tempo adjusted and crossfaded.</p>']
    for c in sources.values():
        credits.append('<p><a href="{}">{}</a> by {} · <a href="{}">License</a></p>'.format(
            *(html.escape(c[k]) for k in ('page','title','artist','license'))))
    (public/'credits.html').write_text('\n'.join(credits))
    template = (HERE/'blind_player.html').read_text()
    template = template.replace('BLIND 02',f'BLIND {number:02}').replace('blind02.v1',f'blind{number:02}.v1')
    (public/'index.html').write_text(template.replace('CLIP_COUNT',str(len(selections))))


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv)>1 else 2)
